#!/usr/bin/env python3
"""autotest — 蒸馏卡自动实测闭环（0925 d7，与 attack.py 解耦）
选池中卡 → vulhub compose 自动起靶(宿主端口改写防冲突) → autoshot 实测
→ 不中带源文+lint缺陷+实测响应回流 LLM 重写整卡 → 重测 rounds 轮
→ 中=verified 入册 / 仍不中=demoted 记死因。跑完收靶(down -v)。
用法: python3 autotest.py [--keys k1,k2] [--limit N] [--rounds 2] [--keep] [--base-port 18200]
依赖: distill.py(llm/parse_card/池) + autoshot.py(CLI) + docker compose
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import distill

HERE = os.path.dirname(os.path.abspath(__file__))
TGT_ROOT = "/tmp/tgt/autotest"

REWRITE_PROMPT = """你是攻击卡修复器。一张蒸馏攻击卡在自建 vulhub 靶实测未实锤。
根据三样材料重写整卡: ①源文档原文 ②当前卡 ③lint 缺陷标记+实测各步响应。

输出纯 JSON（不要解释），字段同蒸馏 schema:
{"key": "...", "title": "...", "match": [...], "action": "...", "fire": [...], "notes": "..."}

修复纪律（d4~d6 失真家族全量禁令）:
- payload 逐字复制文档 PoC——禁改写/简化/重新编码; 多步 PoC 全部步骤保留一步一 tag（如先清沙盒再 exec）
- 禁 curl -F（双 boundary 头）→ printf '%b' '...' > /tmp/.body 落盘 + curl --data-binary @/tmp/.body, Content-Type 手写 boundary 本体(----X 四杠), 行内分隔符才是 --X
- query 参数含 {} # 等特殊字符 → 全量 %XX 手工编码 + curl --globoff; 禁 --data-urlencode 处理它们（不编 {} 会 400）
- shell 单引号必须配对(奇数=断链), 嵌套外双内单; 禁把 printf 放进 $()（剥 CRLF）
- {T} 代表目标 URL(已含 http://), 禁 http://{T}/target:port/127.0.0.1 字面量
- verify.contains 必须特异（漏洞效应: uid=/报错回显/求值结果如 54289/配置泄露原文）; 禁 fire 自己 echo 的词/URL 自带词/Set-Cookie/状态码类泛词
- match 只探路径存活（可不写 contains）, 实锤全靠 verify——实测 200 但判据未中说明 payload 没生效而非指纹问题
- 读实测响应定位: 400=URL编码问题; id="" 或参数空=multipart 解析失败; 404=路径错(回查文档); 500=形态错(对照文档 PoC 原文)

材料:
"""


def sh(cmd, timeout=120):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)


def free_port(base, used):
    p = base
    while p in used or p < 65535:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", p)) != 0 and p not in used:
                used.add(p)
                return p
        p += 1
    return None


def spawn(key, src, base):
    """拷靶目录到 /tmp, 宿主端口全量改写, compose up。返回 web 端口(第一个映射)。"""
    d = os.path.dirname(src)
    if not os.path.exists(os.path.join(d, "docker-compose.yml")):
        return None, f"无 compose: {d}"
    tgt = os.path.join(TGT_ROOT, key)
    cmpf = os.path.join(tgt, "docker-compose.yml")
    shutil.rmtree(tgt, ignore_errors=True)
    shutil.copytree(d, tgt, ignore=shutil.ignore_patterns(".git"))
    with open(cmpf, encoding="utf-8") as f:
        yml = f.read()
    used = set()
    repl = {}

    def sub(m):
        old = m.group(2)
        np = repl.get(old) or free_port(base, used)
        repl[old] = np
        return f"{m.group(1)}{np}{m.group(3)}"

    yml2 = re.sub(r'(?m)^(\s*-\s*"?)(\d+)(:\d+"?)', sub, yml)
    web = re.search(r'(?m)^\s*-\s*"?(\d+):\d+"?', yml2)
    if not web:
        return None, "compose 无端口映射"
    with open(cmpf, "w", encoding="utf-8") as f:
        f.write(yml2)
    proj = f"at_{key}"
    r = sh(f"docker compose -p {proj} -f {cmpf} up -d --build", timeout=900)
    if r.returncode != 0:
        sh(f"docker compose -p {proj} -f {cmpf} down -v --remove-orphans")
        return None, f"up失败: {(r.stderr or r.stdout)[-200:]}"
    return int(web.group(1)), proj


def wait_up(port, timeout=300):
    """TCP 通 ≠ HTTP 就绪: docker-proxy 即刻通, Tomcat/Spring init 数十秒。
    轮询 HTTP 任意状态码(2xx~5xx 均算起来了, 连不上/超时继续等)。"""
    t0 = time.time()
    up = False
    while time.time() - t0 < timeout:
        with socket.socket() as s:
            s.settimeout(2)
            up = s.connect_ex(("127.0.0.1", port)) == 0
        if up:
            try:
                import urllib.request
                urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5)
                return True
            except urllib.error.HTTPError:
                return True  # 4xx/5xx 也是 HTTP 已就绪
            except Exception:
                pass
        time.sleep(5)
    return False


def shoot(key, port):
    r = sh(f"cd {HERE} && python3 autoshot.py http://127.0.0.1:{port} --cards {key}", timeout=300)
    fp = os.path.join(HERE, "run", f"autoshot_127.0.0.1_{port}.json")
    if not os.path.exists(fp):
        return None, r.stdout[-300:]
    with open(fp, encoding="utf-8") as f:
        rep = json.load(f)
    for c in rep.get("cards", []):
        if c["key"] == key:
            return c, None
    return None, "战报无该卡(match未中)"


def promote_one(c):
    with open(distill.PLAYBOOK, encoding="utf-8") as f:
        pb = json.load(f)
    pb[c["key"]] = {
        "match": c["match"], "title": c["title"], "action": c["action"],
        "distilled": True, "src": c["src"],
        **({"fire": c["fire"]} if c.get("fire") else {}),
    }
    with open(distill.PLAYBOOK, "w", encoding="utf-8") as f:
        json.dump(pb, f, ensure_ascii=False, indent=1)


def rewrite(c, card_rep):
    """LLM 回流重写整卡（key/src/status 保持）。失败抛异常由调用方降级。"""
    with open(c["src"], encoding="utf-8") as f:
        raw = f.read()[:9000]
    steps = [{"tag": s.get("tag", ""), "code": s.get("code"),
              "resp_head": (s.get("resp_head") or "")[:150]} for s in card_rep.get("steps", [])]
    q = json.dumps({"当前卡": {k: c.get(k) for k in ("key", "title", "match", "action", "fire")},
                    "lint缺陷": [seg for seg in re.split(r"[;|]\s", c.get("notes", "")) if "lint:" in seg],
                    "实测": {"verdict": card_rep.get("verdict", ""), "steps": steps}},
                   ensure_ascii=False)
    nc = distill.parse_card(distill.llm(REWRITE_PROMPT + f"①源文档[{c['src']}]:\n{raw}\n\n②③: {q}"))
    if not nc:
        raise RuntimeError("rewrite 输出不符 schema")
    nc["key"] = c["key"]  # 撞车防线: key/src/status 不许动
    for k in ("src", "status", "notes"):
        nc[k] = c.get(k, nc.get(k))
    return nc


def main():
    argv = sys.argv[1:]
    def opt(name, default=None):
        return argv[argv.index(name) + 1] if name in argv else default
    keys = set(opt("--keys", "").split(",")) - {""}
    limit = int(opt("--limit", 5))
    rounds = int(opt("--rounds", 2))
    keep = "--keep" in argv
    base = int(opt("--base-port", 18200))

    pool = distill.load_pool()
    cards = [c for c in pool["cards"]
             if (not keys or c["key"] in keys)
             and c["status"] in ("candidate", "promoted", "verified")
             and c.get("fire") and c.get("src") and os.path.exists(c["src"])]
    if keys:
        cards = [c for c in cards if c["key"] in keys] or \
                [c for c in pool["cards"] if c["key"] in keys]
    cards = cards[:limit] if limit else cards
    print(f"[autotest] 待测 {len(cards)} 卡, rounds={rounds}, base_port={base}")
    stat = {"verified": 0, "demoted": 0, "error": 0, "rewrote": 0}
    for i, c in enumerate(cards):
        key = c["key"]
        port, proj = spawn(key, c["src"], base)
        if not port:
            c["notes"] = (c.get("notes", "") + f" | autotest0925: 起靶失败[{proj}]").strip(" |")
            stat["error"] += 1
            print(f"[{i+1}/{len(cards)}] {key} 起靶失败: {proj}", flush=True)
            continue
        try:
            if not wait_up(port):
                raise RuntimeError(f"端口 {port} {300}s 不通")
            ok = False
            card_rep = None
            err = None
            llm_fail = False
            for r in range(rounds):
                promote_one(c)
                card_rep, err = shoot(key, port)
                if card_rep and str(card_rep.get("verdict", "")).startswith("实锤"):
                    ok = True
                    break
                if r < rounds - 1:
                    if card_rep is None and "match未中" in err:
                        # LLM 惯性不改 match(s2_032/confluence 两度实证), 机械宽进: 自有靶指纹页不在首页, 探活即命中
                        c["match"] = [{"method": "GET", "path": "/"}]
                        continue
                    try:
                        nc = rewrite(dict(c), card_rep or {})  # 先算再清: clear 后 dict(c) 是空卡
                        c.clear()
                        c.update(nc)
                        stat["rewrote"] += 1
                    except Exception as e:
                        c["notes"] = (c.get("notes", "") + f" | autotest0925: 回流失败[{e}]").strip(" |")
                        print(f"[{i+1}] {key} 回流失败: {e}", flush=True)
                        llm_fail = True
                        break
            if ok:
                c["status"] = "verified"
                c["notes"] = (c.get("notes", "") + f" | autotest0925: 实锤({card_rep['verdict']})").strip(" |")
                promote_one(c)
                stat["verified"] += 1
            elif not llm_fail:
                c["status"] = "demoted"
                vd = card_rep.get("verdict", err or "?") if card_rep else (err or "?")
                c["notes"] = (c.get("notes", "") + f" | autotest0925: {rounds}轮未实锤[{vd}]").strip(" |")
                stat["demoted"] += 1
            print(f"[{i+1}/{len(cards)}] {key}: "
                  f"{'实锤' if ok else c['status']} @ {card_rep['verdict'] if card_rep else err}", flush=True)
        except Exception as e:
            stat["error"] += 1
            c["notes"] = (c.get("notes", "") + f" | autotest0925: 异常[{str(e)[:120]}]").strip(" |")
            print(f"[{i+1}/{len(cards)}] {key} 异常: {e}", flush=True)
        finally:
            if proj and not keep:
                sh(f"docker compose -p {proj} down -v --remove-orphans", timeout=120)
        distill.save_pool(pool)
    print(f"[autotest] 收工: verified {stat['verified']}, demoted {stat['demoted']}, "
          f"error {stat['error']}, 回流重写 {stat['rewrote']}")


if __name__ == "__main__":
    main()
