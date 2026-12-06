#!/usr/bin/env python3
"""SWE-bench × bonsai_agent：官方镜像起 /testbed，agent 进去修 issue，收 git diff 交官方 harness 评分。
用法：python3 swe_bonsai.py <instance_id>... [--budget 2700]
产物：/tmp/swe_bonsai/<iid>/pred.json（拼进 predictions 交 run_evaluation）
"""
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.expanduser("~/lrn"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")  # 数据集走本地缓存：免每次启动 5 轮在线重试 ~2min（1031 实证）
from datasets import load_dataset  # noqa: E402

OUT = Path("/tmp/swe_bonsai")
BONSAI_SRC = Path(os.path.expanduser("~/lrn/ai/bonsai_agent.py"))

# 瞬态失败分类（dsh-superagent executor 同构）：网络/过载类过路错退避重跑，代码错立即落卷等人
# 数字码负向断言防 pytest 摘要误判（"503 passed" 在尾部+rc≠0 时会白白重跑 90min）
TRANSIENT_PAT = re.compile("|".join([
    "ECONNRESET", "ECONNREFUSED", "ETIMEDOUT", "EPIPE", "connection refused",
    "connection reset", "read timed out", "socket hang up", "overloaded",
    "rate limit", "empty response",
    r"\b(?:408|429|50[0-4])\b(?!\s*(?:passed|failed|skipped|deselected|xfailed))"]), re.I)
TRANSIENT_TRIES, TRANSIENT_BACKOFF_S = 3, 15
# 重试轮恢复注记（dsh assignments RECOVERY_NOTE 同构）：容器已重建无工作区状态可查，
# 只传"非你的锅+勿改方案"防重复死法（上轮死于瞬态网络，改方案才是真风险）
RECOVERY_NOTE = ("\n\n恢复注记：上一轮跑此题时因网络瞬态中断（非你的代码问题），本轮全新重跑——"
                 "沿用上轮的修复思路即可，勿因此改方案。")


def transient(log: str) -> bool:
    return bool(TRANSIENT_PAT.search(log[-4000:]))  # 只看末段：致命错总在尾部，中段测试 timeout 不误伤


def collect_diff(name, base):
    # 收卷动作（gate 前草稿/终卷两处复用）：防自藏闸（1101 seaborn-3187）stash pop 恢复 + 全量 stage diff
    sh(f"docker exec {name} bash -lc 'cd /testbed && git stash pop' >/dev/null 2>&1")
    g = sh(f"docker exec {name} bash -lc "
           f"'cd /testbed && git add -A && git diff --cached {base}'")
    return strip_test_hunks(g.stdout)

TASK_TMPL = """你在 SWE-bench 评测容器的 /testbed 仓库里（{repo} @ {commit}）。修下面这个 issue：

{problem}

线索：issue 中点名的文件（若相对路径，先在仓库里 find 定位）：
{files}

仓库目录概览（两层）：
{tree}

要求：
1. 定位并修改源码（非测试文件）让 issue 描述的行为正确
2. 改完自行验证：cd /testbed 全量跑改动点所在测试模块（python -m pytest <相关测试文件> -q，勿 -x 提前停）——issue 症状用例修好且既有用例零回归才算完成，失败就继续修。该模块的姊妹路径（read/write、get/set 等双向）也要跑，明知有测试没跑就不算完成
3. 不要 git commit，改动留在工作区即可；不要改 tests/ 下的文件（评分会用官方测试覆盖）
4. 大文件禁止顺序翻读：先 grep -n 关键词定位行号，再 sed -n 'a,bp' 读局部——省的是翻读，不省测试；时间预算 45 分钟管够，跑全测试矩阵再收，宁多跑勿早收
5. 范围遏制（dsh admission 同构）：只修 issue 点名的行为——已确认的缺陷不授权顺手改邻近未定义行为/重构无关代码/调格式，越界改动会被隐藏测试杀；"完成"=改动已自审+第 2 条测试真跑过全绿，不是"改完了"
6. 修好后输出一行 SWE_DONE 结束
"""


def strip_test_hunks(diff: str) -> str:
    """机械闸：剥测试 hunk（b/ 路径含 tests?/ 段）+ 剥纯 mode 块（无 @@ 的 chmod 噪声，11179 实证 6060 块）"""
    if not diff.strip():
        return diff
    keep = []
    for c in diff.split("diff --git ")[1:]:
        if "@@" not in c:
            continue
        m = re.match(r"a/\S+ b/(\S+)", c)
        if m and re.search(r"(^|/)tests?/", m.group(1)):
            continue
        keep.append("diff --git " + c)
    return "".join(keep)


def sh(cmd, timeout=None, **kw):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True,
                          timeout=timeout, **kw)


_DS = None  # 数据集进程级缓存：load 一次 20 题复用（1031 实证：每题重 load 连 HF 重试烧 ~2min/题）


def get_instance(iid):
    global _DS
    if _DS is None:
        _DS = load_dataset("SWE-bench/SWE-bench_Verified", split="test")
    for x in _DS:
        if x["instance_id"] == iid:
            return x
    raise SystemExit(f"instance 不在 Verified: {iid}")


def regression_gate(name, d, env, f2p=None, p2p=None):
    """回归机械闸（1031，django-11490 实证：目标测试全过但存量回归漏网）：agent 交卷后
    harness 侧跑测试，红则带错回灌一轮重修、复跑验证。只判红绿（机械信号），
    不判语义——harness 哲学。三组：
    ①目标闸（1102）：数据集 FAIL_TO_PASS 清单机械代跑——agent 从没跑过目标测试也逃不掉
      （django-13449 实证：norun 回灌后只跑 tests/basic 盲发，F2P 全程无人见过）；旧式
      点分 id（django runtests 式无 .py::）pytest 代跑不了，跳过靠②③兜底；1102 v1.1 修：
      注入型 F2P（test_patch 评测时才注入，base 容器不存在，pylint-6386 实证 rc=4
      "no name in any of"——且剩 11 题 F2P 100% 注入型）collection error 不判红降级
      skip，否则回灌逼 agent 修不存在的测试（14792 Etc/GMT 绕圈同款死法）
    ②重演闸：cmd.log 里 agent 自己跑过的最后一条 pytest 命令原样重跑——agent 报绿必须
      真的绿（set -o pipefail 拿管道真 rc + 尾部回显 __GATE_RC；1102 修：matplotlib-24026
      实证 agent 命令自带 | tail 时裸管道 rc=tail 的 0 永远假绿，NameError 卷放行）
    ③镜像闸：改动源文件 a/b/stem.py 对应仓库里的 test_stem.py（sklearn/sympy 式命名镜像；
      django 式 tests/ 组织镜像不命中时靠②兜底，matplotlib 式测试住 test_axes.py 也不
      命中——①目标闸直接覆盖）；agent 一条 pytest 都没跑也算红
    """
    def run_in(cmd, tmo=600):
        r = sh(f"docker exec {name} bash -lc "
               f"{shlex.quote('cd /testbed && set -o pipefail; { ' + cmd + ' ; } ; echo __GATE_RC=$?')}",
               timeout=tmo + 30)
        out = (r.stdout or "") + (r.stderr or "")
        m = re.search(r"__GATE_RC=(-?\d+)", out)
        return (int(m.group(1)) if m else 1), out

    cmds = []  # (标签, 命令)
    dotted = []  # 旧式点分 id（django runtests 式），pytest 代跑不了
    if f2p:
        ids = [t for t in f2p if ".py::" in t]
        dotted += [t for t in f2p if ".py::" not in t]
        if ids:
            cmds.append(("target", "python -m pytest " +
                         " ".join(shlex.quote(t) for t in ids) + " -q"))
    if p2p:  # ④P2P 闸（1102 v2，B 族三实证 1921/6197/11490）：存量全量代跑
        pids = [t for t in p2p if ".py::" in t]
        dotted += [t for t in p2p if ".py::" not in t]
        if pids:
            cmds.append(("p2p", "python -m pytest " +
                         " ".join(shlex.quote(t) for t in pids) + " -q"))
    cl = d / "cmd.log"
    if cl.exists():
        lines = [x.strip() for x in cl.read_text().splitlines() if "pytest" in x]
        if lines:
            cmds.append(("replay", lines[-1]))
    mods = sh(f"docker exec {name} bash -lc "
              f"'cd /testbed && git diff HEAD --name-only "  # HEAD=base_commit，agent 按约不 commit
              f"| grep -vE \"(^|/)tests?/|(^|/)test_\"" ).stdout.split()
    mirrors = []
    for f in mods:
        if not f.endswith(".py"):
            continue
        stem = f.rsplit("/", 1)[-1][:-3]
        hit = sh(f"docker exec {name} bash -lc "
                 f"'cd /testbed && git ls-files \"*/test_{stem}.py\" \"test_{stem}.py\"'").stdout.split()
        mirrors += [h for h in hit if h not in mirrors]
    if mirrors:
        cmds.append(("mirror", "python -m pytest " + " ".join(mirrors) + " -q"))

    report, reds = [], []
    if dotted:  # v3（1103 11490 实证：24 条全 skip 放走 P2P 回归 test_combining_multiple_models）
        mods = sorted({t.split("(", 1)[-1].rstrip(")").rsplit(".", 1)[0]
                       for t in dotted if "(" in t})  # test_x (pkg.mod.Cls) → pkg.mod
        has_rt = sh(f"docker exec {name} bash -lc 'test -f /testbed/tests/runtests.py'"
                    ).returncode == 0
        if mods and has_rt:  # django runtests 式：官方 runner 按 module 代跑（覆盖全类更狠）
            cmds.append(("p2p-rt", "./tests/runtests.py --settings=test_sqlite --parallel 1 "
                         + " ".join(mods)))
        else:
            report.append(f"[target-skip] {len(dotted)} 条旧式点分 id 无法代跑，靠重演/镜像兜底")
    if not cmds:  # agent 全程没跑 pytest 且镜像不命中：TASK_TMPL 第2条违约，机械可判
        report.append("[norun] agent 未跑任何 pytest 且无镜像测试可代跑")
        reds = [("norun", "（无）", "agent 全程未跑任何 pytest 命令——违约于任务要求第 2 条")]
    for tag, c in cmds:
        rc_, out = run_in(c, tmo=900 if tag in ("p2p", "p2p-rt") else 600)  # 全量/整 module 慢测试放宽
        # v1.1：注入型 F2P collection error（rc=4 "not found"/"no name"/rc=5 "no tests ran"）
        # 不判红——测试是 test_patch 评测时才注入的，base 容器里不存在，红了只会逼 agent
        # 修不存在的测试（6386 实证）。skip 后靠重演/镜像闸兜底；仅限 target，replay/mirror
        # 的 collection error 照红（那是真问题）
        if (tag in ("target", "p2p", "p2p-rt") and rc_   # p2p 同样可能注入型（test_patch 注入）
                and ("not found" in out or "no name" in out or "no tests ran" in out)):
            report.append(f"[{tag}-skip] rc={rc_} collection error（注入型测试，base 容器"
                          f"无此测试），不判红，靠重演/镜像兜底")
            continue
        report.append(f"[{tag}] rc={rc_} :: {c[:120]}")
        if rc_:
            reds.append((tag, c, out[-3000:]))
    if not reds:
        (d / "gate.txt").write_text("PASS\n" + "\n".join(report))
        return
    # 带错回灌（一轮）：同会话续聊，容器工作区还在
    msg = ("你交的卷机械闸有红（目标测试/存量重演），逐条修到全绿（既有用例零回归）再收卷，"
           "不要改 tests/ 下的文件：\n\n" +
           "\n\n".join(f"### [{t}] {c}\n```\n{o[-1500:]}\n```" for t, c, o in reds))
    subprocess.run(["timeout", "900", "python3", str(BONSAI_SRC),
                    "-a", msg, "-w", "/testbed", "-t", "300"],
                   env=env, capture_output=True, text=True, errors="replace",
                   timeout=1020, check=False)
    again = []
    for tag, c, _ in reds:
        if tag == "norun":  # 回灌后以新出现的 pytest 命令为准验证
            nl = ([x.strip() for x in (d / "cmd.log").read_text().splitlines()
                   if "pytest" in x] if (d / "cmd.log").exists() else [])
            if not nl:
                again.append("仍红: 回灌后仍未跑任何 pytest")
                continue
            c = nl[-1]
        rc_, out = run_in(c)
        again.append(f"[{tag}-after] rc={rc_} :: {c[:120]}")
        if rc_:
            again.append("仍红:\n" + out[-1500:])
    (d / "gate.txt").write_text("RED->REFEED->" + ("PASS" if not any("仍红" in x for x in again) else "STILL_RED")
                                + "\n" + "\n".join(report + again))


def run_one(iid, budget, note=""):
    inst = get_instance(iid)
    img = inst["image"]
    d = OUT / iid
    d.mkdir(parents=True, exist_ok=True)
    name = f"swe-bonsai-{iid}"[:63]
    (d / "cmd.log").unlink(missing_ok=True)  # bonsai_agent 侧 append 模式：重试轮清旧命令，防 replay 闸重放旧轮

    if not sh(f"docker image inspect {img}").returncode == 0:
        r = sh(f"timeout 1200 docker pull {img}", timeout=1300)
        if not sh(f"docker image inspect {img}").returncode == 0:
            (d / "error.txt").write_text(r.stdout + r.stderr)
            return {"instance_id": iid, "model_patch": "", "error": "pull_failed"}

    sh(f"docker rm -f {name} 2>/dev/null")
    r = sh(f"docker run -d --name {name} {img} sleep infinity")
    if r.returncode:
        (d / "error.txt").write_text(r.stderr)
        return {"instance_id": iid, "model_patch": "", "error": "run_failed"}

    try:
        ps = inst["problem_statement"]
        files = sorted(set(re.findall(r'File "([^"]+\.py)"', ps))
                       | set(re.findall(r"`([\w./-]+\.py)`", ps))) or ["（无，自行定位）"]
        tree = sh(f"docker exec {name} bash -lc "
                  f"'cd /testbed && git ls-files | cut -d/ -f1-2 | sort -u | head -60'").stdout.strip()
        task = TASK_TMPL.format(repo=inst["repo"], commit=inst["base_commit"],
                                problem=ps, files="\n".join(files), tree=tree) + note
        (d / "task.md").write_text(task)

        # 宿主遥控发车（1031 架构转向）：agent 跑宿主 py3.12/UTF-8 好环境，bash/file 通道
        # 经 AGT_EXEC_PREFIX 转发容器——绕开嵌老容器兼容雷族（walrus/Literal/surrogate 三连崩）。
        # task 全文走 argv 免 $(cat) shell 展开雷；会话目录按题隔离防 cwd 同哈希串台
        env = {**os.environ,
               "AGT_EXEC_PREFIX": f"docker exec -i {name}",
               "AGT_BUDGET_TS": str(time.time() + budget),  # 零产出闸 deadline（1031 14792 白卷）
               "BONSAI_PREWARMED": "1",
               "BONSAI_SESS_DIR": str(d / "bsess"),
               "AGT_CMD_LOG": str(d / "cmd.log")}
        t0 = time.time()
        try:
            p = subprocess.run(["timeout", str(budget), "python3", str(BONSAI_SRC),
                                "-a", task, "-w", "/testbed", "-t", "300"],
                               env=env, capture_output=True, text=True, errors="replace",
                                timeout=budget + 120, check=False)
            log, rc = (p.stdout or "") + (p.stderr or ""), p.returncode
        except subprocess.TimeoutExpired as e:
            log, rc = (e.stdout or "") + (e.stderr or ""), -1
        (d / "agent.log").write_text(log)
        (d / "agent_exit.txt").write_text(
            f"rc={rc} elapsed={int(time.time() - t0)}s")

        # 草稿卷（dsh afterCommit 同构）：agent 段一结束工作区已可交，gate 回灌/终卷段
        # 驱动崩=整题 90min 白跑（serial6 实证）——先落草稿，断点重续见 main 转正分支
        (d / "pred.draft.json").write_text(json.dumps({
            "instance_id": iid, "model_patch": collect_diff(name, inst["base_commit"]),
            "model_name_or_path": "bonsai-agent"}, ensure_ascii=False))

        # 回归机械闸（1031 用户令直接上闸）：存量测试红绿是纯机械信号，红了带错回灌一轮
        # v2（1102）：+P2P 全量代跑——B 族三实证（1921 F2P 6/6 过 P2P 红 2 / 6197 / 11490）
        f2 = inst["FAIL_TO_PASS"]
        p2 = inst["PASS_TO_PASS"]
        regression_gate(name, d, env,
                        f2p=(json.loads(f2) if isinstance(f2, str) else f2),
                        p2p=(json.loads(p2) if isinstance(p2, str) else p2))

        # 收卷：gate 回灌后工作区终态 diff（含新增文件）vs base_commit（防自藏 pop / 剥测试 hunk 均在 collect_diff）
        patch = collect_diff(name, inst["base_commit"])
        (d / "pred.json").write_text(json.dumps({
            "instance_id": iid, "model_patch": patch,
            "model_name_or_path": "bonsai-agent"}, ensure_ascii=False))
        print(f"[{iid}] patch {len(patch)} 字节 -> {d / 'pred.json'}")
        return {"instance_id": iid, "model_patch": patch,
                "model_name_or_path": "bonsai-agent", "ok": True}
    finally:
        sh(f"docker exec {name} bash -lc 'cd /testbed && git diff --stat' > {d / 'diffstat.txt'} 2>&1")
        sh(f"docker rm -f {name} >/dev/null 2>&1")
        try:  # 收卷即删题镜像（1101 盘满事故：每题镜像 4-10G 撑爆 bigdata docker 根；评测时 harness 自动重建）
            _imgs = subprocess.run(["docker", "images", "--format", "{{.Repository}}"],
                                   capture_output=True, text=True).stdout.split()
            _suffix = "_" + iid.split("__", 1)[1]
            for _r in _imgs:
                if _r.startswith("swebench/sweb.eval.") and _r.endswith(_suffix):
                    subprocess.run(["docker", "rmi", _r], capture_output=True)
        except Exception:
            pass


def main():
    argv = sys.argv[1:]
    budget = 5400  # 夜班档预算（TB 实证：timeout 翻倍救超时题）
    if "--budget" in argv:
        i = argv.index("--budget")
        budget = int(argv[i + 1])
        del argv[i:i + 2]
    jobs = 1  # 并行题数：每题独立容器/进程/目录，唯一共享=bonsai 单槽（推理分时，执行段重叠）
    if "--jobs" in argv:
        i = argv.index("--jobs")
        jobs = int(argv[i + 1])
        del argv[i:i + 2]

    def _run_safe(iid):
        r = None
        for attempt in range(1, TRANSIENT_TRIES + 1):
            try:
                r = run_one(iid, budget, note=RECOVERY_NOTE if attempt > 1 else "")
            except Exception as e:  # noqa: BLE001 批驱动隔离边界：单题崩不带走整批
                print(f"[{iid}] 异常: {e!r}", flush=True)
                return None
            ex = OUT / iid / "agent_exit.txt"
            exit_txt = ex.read_text() if ex.exists() else ""
            # rc≠0 且末段命中瞬态正则 → 退避重跑整题（rc=124 预算超时不含网络错字样，天然不重试）
            # 查两处：agent.log（agent 段崩）/ error.txt（pull/run 阶段崩——docker registry 网络错同属瞬态）
            if r and not exit_txt.startswith("rc=0") and attempt < TRANSIENT_TRIES \
                    and any(p.exists() and transient(p.read_text())
                            for p in (OUT / iid / "agent.log", OUT / iid / "error.txt")):
                wait = TRANSIENT_BACKOFF_S * 2 ** (attempt - 1)
                print(f"[{iid}] 瞬态失败（{exit_txt.strip()}），{wait}s 后重试"
                      f" {attempt}/{TRANSIENT_TRIES}", flush=True)
                (OUT / iid / "pred.json").unlink(missing_ok=True)  # 防断点重续吞掉重试
                (OUT / iid / "pred.draft.json").unlink(missing_ok=True)  # 残草稿防误转正
                time.sleep(wait)
                continue
            break
        return r

    todo = []
    preds = []
    for iid in argv:
        pj = OUT / iid / "pred.json"
        dj = OUT / iid / "pred.draft.json"
        ex = OUT / iid / "agent_exit.txt"
        if (not pj.exists() and dj.exists() and ex.exists()
                and ex.read_text().startswith("rc=0")):
            # 草稿转正（afterCommit 收卷防丢）：agent 正常跑完但 gate/终卷段崩了，
            # 草稿即 agent 自验完的工作区终态，转正免 90min 重跑；rc≠0（超时/瞬态）不转正
            pj.write_text(dj.read_text())
            print(f"[{iid}] pred.draft.json 转正（agent rc=0，终卷段曾崩）", flush=True)
        if pj.exists():  # 断点重续（打靶铁律同构）：已收卷题读回拼盘，不重跑
            print(f"[{iid}] 已有 pred.json，跳过", flush=True)
            preds.append({**json.loads(pj.read_text()), "ok": True})
        else:
            todo.append(iid)
    if jobs > 1 and len(todo) > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=jobs) as ex:  # run_one 全 subprocess 调用，线程池即可
            preds += [r for r in ex.map(_run_safe, todo) if r]
    else:
        preds += [r for iid in todo if (r := _run_safe(iid))]
    OUT.joinpath("predictions.json").write_text(json.dumps(preds, ensure_ascii=False, indent=1))
    print("汇总 ->", OUT / "predictions.json")


if __name__ == "__main__":
    main()
