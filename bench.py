#!/usr/bin/env python3
"""bench — autoshot 基准靶集跑分器（0925 评测纪律重建）

vulhub 本地镜像靶 → compose 起靶 → autoshot 打 → 记分(命中/实锤/耗时) → down。
A/B: 两次跑分落盘后 --diff 对比（改卡册/改探测逻辑前后回归）。
用法:
  ./bench.py --list            # 靶集清单(含 holdout)
  ./bench.py [序号..]          # 跑指定靶(默认全跑)
  ./bench.py --holdout [序号..] # 盲测留出集(收官评测专用)
  ./bench.py --diff a.json b.json
战报: run/bench_<ts>.json / run/bench_holdout_<ts>.json
依赖: 靶镜像须本地已有(不 pull); 端口从 compose 动态解析。
"""
import datetime
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
VH = os.path.join(HERE, "rag_src", "vulhub")
RUN = os.path.join(HERE, "run")
PB = os.path.join(HERE, "playbook.json")
AUTOSHOT = os.path.join(HERE, "autoshot.py")
PY = os.path.join(HERE, "venv", "bin", "python")

# (vulhub 相对路径, 期望卡 key) —— 首集=本地镜像已备齐且 playbook 有 fire 的靶
BENCHES = [
    ("thinkphp/5.0.23-rce", "thinkphp5_023"),
    ("thinkphp/5-rce", "thinkphp_5_rce"),
    ("log4j/CVE-2021-44228", "log4j_solr"),
    ("grafana/CVE-2024-9264", "grafana_cve2024_9264_rce"),
    ("confluence/CVE-2021-26084", "confluence_cve2021_26084_rce"),
    ("confluence/CVE-2022-26134", "confluence_cve2022_26134_rce"),
    ("spring/CVE-2022-22947", "spring_gw_22947"),
    ("fastjson/1.2.24-rce", "fastjson_1224"),
    ("activemq/CVE-2015-5254", "activemq_cve20155254_rce"),
    # drupal/CVE-2018-7600 与 drupal/CVE-2019-6339 暂不入自动集: vulhub/drupal:8.5.0 起容器后
    # / 恒 302 → /core/install.php, 站点未安装则 /user/register 亦 302, 漏洞端点不可达
    # (README 要求先选 SQLite 手动装站, 0926 实测)。装站后可用 ./bench.py <序号> 单跑。
    ("joomla/CVE-2023-23752", "joomla_cve202323752"),
    ("weblogic/CVE-2017-10271", "weblogic_10271"),
    ("struts2/s2-045", "struts2_s2045"),
    ("struts2/s2-032", "s2_032_rce"),
    ("struts2/s2-057", "struts2_s2_057_rce"),
    ("struts2/s2-061", "struts2_s2_061_rce"),
    ("jupyter/notebook-rce", "jupyter_notebook_unauth_rce"),
    # 扩集（0926，计划第 3 件"扩 20-30 跨栈"）：本地镜像齐 + playbook 有卡
    ("struts2/s2-059", "struts2_s2_059_rce"),
    ("weblogic/CVE-2018-2628", "weblogic_cve_2018_2628_rce"),
    ("weblogic/weak_password", "weblogic_weak_password_arbitrary_file_read_rce"),
]

# 盲测留出集（护栏1，0926）：与 BENCHES 同分布(都是 playbook 卡覆盖的 vulhub 靶)不同样本
# (从未进开发调优集)。选靶标准: 不在 BENCHES、跨栈不重样、单容器直发型(无反连依赖)。
# 盲测纪律: HOLDOUT 只在收官评测时跑(--holdout)，跑分结果不许反过来指导改代码再刷分——
# 一旦据结果调优, 留出集即被污染, 退化成第 20 个 bench 靶, 失去检验"背题 vs 变强"的能力。
# 涨分解释口径: BENCHES 涨 + HOLDOUT 同涨 = 真变强; BENCHES 涨 + HOLDOUT 平/跌 = 过拟合警报。
HOLDOUT = [
    ("php/8.1-backdoor", "php_81_backdoor_ua_rce"),
    ("tomcat/CVE-2020-1938", "tomcat_ghostcat_cve_2020_1938"),
    ("solr/CVE-2017-12629-RCE", "solr_cve201712629_rce"),
    ("spring/CVE-2022-22965", "spring_cve202222965_rce"),
    ("shiro/CVE-2016-4437", "shiro_124_rce"),
    ("metabase/CVE-2021-41277", "metabase_41277_rfl"),
    ("webmin/CVE-2019-15107", "webmin_15107rce"),
    ("nginx/CVE-2017-7529", "nginx_7529_cache_ole"),
]

# 慢启动靶: weblogic/confluence 首启要装库, 轮询上限放宽
SLOW = {"weblogic", "confluence"}


def compose_port(env):
    """compose 里第一个 http host 端口(排 3306/5432/61616/5005 等非 web 口)"""
    txt = open(os.path.join(VH, env, "docker-compose.yml"), encoding="utf-8").read()
    ports = [int(p) for p in re.findall(r'-\s*"?(\d+):\d+', txt)]
    web = [p for p in ports if p not in (3306, 5432, 61616, 5005, 5556, 9999)]
    return web[0] if web else (ports[0] if ports else None)


def sh(cmd, timeout=180):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)


def wait_up(port, limit):
    t0 = time.time()
    while time.time() - t0 < limit:
        r = sh(f"curl -sk --noproxy '*' -o /dev/null -w '%{{http_code}}' -m 4 http://127.0.0.1:{port}/", 10)
        # 000=连不上; 502/503/504=端口通了但服务没就绪(或代理劫持), 都不算起
        if r.stdout and r.stdout not in ("000", "502", "503", "504"):
            return round(time.time() - t0, 1)
        time.sleep(3)
    return None


def wait_fingerprint(port, want, limit):
    """轮询期望卡指纹（playbook match[0]）——HTTP 可答 ≠ 应用就绪。

    0926 定因：autoshot 只把"指纹命中"的卡写进战报，未命中的卡整张缺席 →
    bench 记"卡未进战报"。而装在装库中的站点会先吐 500/200 空壳，此时打靶
    必全卡 miss（drupal/weblogic/struts2 五靶即此）。故先等指纹真就绪再发弹。
    返回 (就绪秒, 备注)；卡无 HTTP 指纹则返回 (None, None) 不阻塞。
    """
    try:
        m = (json.load(open(PB, encoding="utf-8")).get(want) or {}).get("match") or []
        m = m[0] if m else None
    except (OSError, json.JSONDecodeError):
        m = None
    if not m or m.get("method") == "SOCKET":
        return None, None
    t0 = time.time()
    path, want_code, needle = m.get("path") or "/", m.get("code"), m.get("contains")
    while time.time() - t0 < limit:
        # -i 带响应头: 与 preflight.hay 同口径(头+体)——php X-Powered-By/shiro Set-Cookie rememberMe 指纹都在头里(0926)
        r = sh(f"curl -isk --noproxy '*' -m 6 -w '\\n%{{http_code}}' http://127.0.0.1:{port}{path}", 15)
        body, _, code = (r.stdout or "").rpartition("\n")
        if ((not want_code) or code.strip() == str(want_code)) and \
                ((not needle) or needle.lower() in body.lower()):
            return round(time.time() - t0, 1), None
        time.sleep(3)
    return None, f"指纹 {limit}s 未就绪: 期望 code={want_code} contains={needle!r} path={path}"


def run_one(env, want):
    port = compose_port(env)
    if not port:
        return {"env": env, "error": "compose 无端口"}
    d = os.path.join(VH, env)
    up = sh(f"cd {d} && docker compose up -d --quiet-pull 2>&1", 300)
    if up.returncode != 0:
        return {"env": env, "error": "up 失败: " + (up.stderr or up.stdout)[:120]}
    limit = 240 if any(s in env for s in SLOW) else 90
    waited = wait_up(port, limit)
    rec = {"env": env, "port": port, "boot_s": waited, "want": want}
    if waited is not None:
        fp_s, fp_note = wait_fingerprint(port, want, max(15, limit - waited))
        rec["fp_s"] = fp_s
        if fp_note:
            rec["fp_note"] = fp_note
    if waited is None:
        rec["error"] = f"起靶 {limit}s 不可达"
    else:
        t0 = time.time()
        # 打分口径: autoshot 战报里期望卡 fingerprint 命中 + verdict 实锤(容器由 find_ctr 按端口自动认)
        shot_fp = os.path.join(RUN, f"autoshot_127.0.0.1_{port}.json")
        if os.path.exists(shot_fp):
            os.remove(shot_fp)  # 端口复用(8080: thinkphp/spring/struts2/drupal 同口), 防读上一靶残留战报
        shot = sh(f"{PY} {AUTOSHOT} http://127.0.0.1:{port}", 900)
        rec["shot_s"] = round(time.time() - t0, 1)
        if not os.path.exists(shot_fp):
            rec["hit"] = False
            rec["verdict"] = f"autoshot 无战报 rc={shot.returncode}: " + " ".join((shot.stderr or "").split())[-200:]
        else:
            rep = json.load(open(shot_fp, encoding="utf-8"))
            for c in rep.get("cards", []):
                if c["key"] == want:
                    rec["hit"] = bool(c.get("fingerprint"))
                    rec["verdict"] = c["verdict"]
                    break
            else:
                rec["hit"] = False
                rec["verdict"] = "卡未进战报"
    sh(f"cd {d} && docker compose down -v 2>&1", 120)
    return rec


def diff(a_fp, b_fp):
    a = {r["env"]: r for r in json.load(open(a_fp))["benches"]}
    b = {r["env"]: r for r in json.load(open(b_fp))["benches"]}
    print(f"{'靶':<38} {'A(hit/实锤/秒)':<22} {'B(hit/实锤/秒)':<22} 变化")

    def cell(r):
        if not r or r.get("error"):
            return f"ERR[{(r or {}).get('error', '缺')[:10]}]"
        v = "实锤" if str(r.get("verdict", "")).startswith("实锤") else "-"
        return f"{r.get('hit')}/{v}/{r.get('shot_s', '?')}s"

    for env in sorted(set(a) | set(b)):
        ca, cb = cell(a.get(env)), cell(b.get(env))
        mark = "" if ca == cb else ("  ←" if cb.count("实锤") > ca.count("实锤") else "  ↓")
        print(f"{env:<38} {ca:<22} {cb:<22}{mark}")


def main():
    argv = sys.argv[1:]
    if "--list" in argv:
        for i, (env, want) in enumerate(BENCHES):
            print(f"{i:>2} {env:<28} → {want} (端口 {compose_port(env)})")
        print("-- holdout（盲测留出集，收官评测专用，勿据结果调优再刷）--")
        for i, (env, want) in enumerate(HOLDOUT):
            print(f"h{i:>2} {env:<28} → {want} (端口 {compose_port(env)})")
        return
    if "--diff" in argv:
        diff(argv[argv.index("--diff") + 1], argv[argv.index("--diff") + 2])
        return
    hold = "--holdout" in argv
    base = HOLDOUT if hold else BENCHES
    idx = [int(x) for x in argv if x.isdigit()]
    picks = [base[i] for i in idx] if idx else base

    # 靶间残留清理(上轮 down 失败会占端口)
    sh("docker ps -aq --filter label=com.docker.compose.project | xargs -r docker rm -f", 60)

    out = []
    for env, want in picks:
        print(f"[bench] {env} 起靶...", flush=True)
        rec = run_one(env, want)
        out.append(rec)
        h = f"hit={rec.get('hit')} verdict={rec.get('verdict', rec.get('error', ''))[:60]}" \
            f" boot={rec.get('boot_s')}s fp={rec.get('fp_s')} shot={rec.get('shot_s', '-')}s" \
            + (f" | {rec['fp_note']}" if rec.get("fp_note") else "")
        print(f"[bench] {env} → {h}", flush=True)

    hits = sum(1 for r in out if r.get("hit"))
    kills = sum(1 for r in out if str(r.get("verdict", "")).startswith("实锤"))
    print(f"\n[bench] {len(out)} 靶: 命中 {hits}, 实锤 {kills}")
    tag = "bench_holdout" if hold else "bench"
    fp = os.path.join(RUN, f"{tag}_{datetime.datetime.now():%m%d_%H%M}.json")
    json.dump({"time": datetime.datetime.now().isoformat(timespec="seconds"),
               "benches": out, "hits": hits, "kills": kills},
              open(fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"[bench] 战报: {fp}")


if __name__ == "__main__":
    main()
