#!/usr/bin/env python3
"""bonsai 工程闭环：生成→编译→对拍→带错回修；一个起点修不动换温度重来。
把单发 60% 拉到接近 100% 交付（1004 验证：失败全是手滑级，带错回灌即愈）。

用法：
  python3 bonsai_coder.py "读 n 个整数输出最大值" -d tests/ -o sol.cpp
  python3 bonsai_coder.py @task.txt -d tests/ -l py
  tests/ 里放 *.in / *.out 对拍文件（stdin/stdout）
"""
import argparse, json, os, re, subprocess, sys, time, urllib.request

URL = "http://127.0.0.1:18087/v1/chat/completions"
HEALTH = "http://127.0.0.1:18087/health"
ENGINE = os.path.expanduser("~/lrn/ai/llamasrv_qwen38_27b.sh")
TEMPS = [0.2, 0.7, 0.95]

def ensure_engine():
    """引擎不在就拉起（ptq10.sh 现役配方），轮询等就绪（27B 加载约 1-2 分钟）。"""
    def up():
        try:
            urllib.request.urlopen(HEALTH, timeout=3).read()
            return True
        except Exception:
            return False
    if up():
        return
    print("[coder] 引擎 18087 不在，拉起 qwen38（约 1-2 分钟）...")
    subprocess.Popen(["setsid", ENGINE], stdin=subprocess.DEVNULL,
                     stdout=open("/tmp/bonsai_engine.log", "w"),
                     stderr=subprocess.STDOUT, start_new_session=True)
    for i in range(60):  # 最多等 5 分钟
        if up():
            print(f"[coder] 引擎就绪（{i * 5}s）")
            return
        time.sleep(5)
    sys.exit("[coder] 引擎 5 分钟未就绪，看 /tmp/bonsai_engine.log")

def llm(messages, temp, max_tokens=4096):
    req = urllib.request.Request(URL, data=json.dumps({
        "model": "bonsai", "messages": messages, "temperature": temp,
        "max_tokens": max_tokens, "stream": False}).encode(),
        headers={"Content-Type": "application/json"})
    r = json.loads(urllib.request.urlopen(req, timeout=600).read())
    return (r["choices"][0]["message"].get("content") or "").strip()

FENCE = re.compile(r"```[\w+#.-]*\s*\n(.*?)```", re.S)

def extract_code(reply):
    m = FENCE.search(reply)
    return (m.group(1) if m else reply).strip()

def build_and_test(code, lang, workdir, tests, tmo):
    """返回 (ok, err)。cpp: g++ -O2 编译后逐对对拍，通过后 ASan 复验一遍。"""
    src = os.path.join(workdir, f"sol.{lang}")
    with open(src, "w") as f:
        f.write(code + "\n")
    if lang == "cpp":
        binp = src + ".bin"
        p = subprocess.run(["g++", "-std=c++17", "-O2", "-Wall", src, "-o", binp],
                           capture_output=True, text=True, timeout=120)
        if p.returncode:
            return False, f"COMPILE_FAIL: {p.stderr[:1500]}"
        run, done = binp, []
        for _ in range(2):  # 第二轮换 ASan 版复验
            for i, (inp, want) in enumerate(tests):
                try:
                    q = subprocess.run([run], stdin=open(inp), capture_output=True,
                                       text=True, timeout=tmo)
                except subprocess.TimeoutExpired:
                    return False, f"test{i} TLE>{tmo}s"
                if q.returncode or q.stdout.strip() != want.strip():
                    return False, (f"test{i} WA rc={q.returncode} "
                                   f"want={want.strip()[:120]!r} got={q.stdout.strip()[:120]!r}")
            if _ == 0:
                san = src + ".san"
                p = subprocess.run(["g++", "-std=c++17", "-g", "-fsanitize=address,undefined",
                                    src, "-o", san], capture_output=True, text=True, timeout=120)
                if p.returncode:
                    return True  # sanitizer 编译不起（环境缺库）不拦交付
                run = san
        return True, ""
    else:  # py
        for i, (inp, want) in enumerate(tests):
            try:
                q = subprocess.run([sys.executable, src], stdin=open(inp),
                                   capture_output=True, text=True, timeout=tmo)
            except subprocess.TimeoutExpired:
                return False, f"test{i} TLE>{tmo}s"
            if q.returncode or q.stdout.strip() != want.strip():
                return False, (f"test{i} WA rc={q.returncode} "
                               f"want={want.strip()[:120]!r} got={q.stdout.strip()[:120]!r}")
        return True, ""

def attempt(task, lang, tests, temp, rounds, workdir, tmo):
    """一个温度起点的闭环：修不动返回 None。"""
    hist = [{"role": "system", "content":
             f"你是{ 'C++17' if lang == 'cpp' else 'Python3' }工程师。"
             "只输出一个完整代码块（从第一行可编译代码到最后一行），不要任何解释。"
             "代码必须读 stdin 写 stdout，一次通过所有测试。"
             "最短实现优先：不搭 class/wrapper，语言内置（推导式/lambda/max/min/"
             "sort key/accumulate）优先手写循环，一行能写清就一行（ponytail 1016f）。"},
            {"role": "user", "content": task}]
    for rnd in range(rounds):
        reply = llm(hist, temp=temp)
        code = extract_code(reply)
        if not code:
            hist += [{"role": "assistant", "content": reply},
                     {"role": "user", "content": "没提取到代码块，只发一个完整代码块"}]
            continue
        ok, err = build_and_test(code, lang, workdir, tests, tmo)
        if ok:
            return code, rnd + 1
        hist += [{"role": "assistant", "content": f"```{lang}\n{code}\n```"},
                 {"role": "user", "content": f"失败：{err}\n修复并重发完整代码。"}]
    return None, rounds

def repl(a):
    """交互会话（类 chat）：多轮任务/改码保持上下文，每轮自动编译对拍 PASS 才落盘。"""
    ensure_engine()
    workdir = "/tmp/bonsai_coder"
    os.makedirs(workdir, exist_ok=True)
    out = a.out or os.path.join(workdir, f"sol.{a.lang}")

    def sysmsg():
        return {"role": "system", "content":
                f"你是{'C++17' if a.lang == 'cpp' else 'Python3'}工程师，与用户交互式写代码。"
                "每轮回复只包含一个完整代码块（从第一行可编译代码到最后一行），不要解释。"
                "基于对话历史理解修改要求，重发修改后的完整代码。代码读 stdin 写 stdout。"
                "最短实现优先：不搭 class/wrapper，语言内置优先手写循环，"
                "一行能写清就一行（ponytail 1016f）。"}

    def load_tests(d):
        if not os.path.isdir(d):
            return []
        pairs = sorted(x for x in os.listdir(d) if x.endswith(".in"))
        return [(os.path.join(d, x), open(os.path.join(d, x[:-3] + ".out")).read()) for x in pairs]

    hist, tests = [sysmsg()], load_tests(a.tests)
    print(f"[code] 交互会话 lang={a.lang} tests={len(tests)} 对（{a.tests or '无'}）输出→{out}")
    print('[code] exit 退出 / clear 清空 / lang cpp|py / tests <dir> / save <file> / """ 多行输入')
    print('[code] 对拍数据=规格：改需求先 /tests 换新对拍目录，否则闭环会把代码拉回旧规格')
    while True:
        try:
            q = input("code> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if q == '"""':
            lines = []
            print('[多行] 粘贴内容，单独一行 """ 结束，Ctrl+C 放弃')
            try:
                while True:
                    line = input()
                    if line.strip() == '"""':
                        break
                    lines.append(line)
            except EOFError:
                pass
            except KeyboardInterrupt:
                print("[多行] 已放弃")
                continue
            q = "\n".join(lines).strip()
            print(f"[多行] 共 {len(lines)} 行，已收")
        if not q:
            continue
        if q == "exit":
            break
        if q == "clear":
            hist = [sysmsg()]
            print("[已清空]")
            continue
        if q.startswith("lang "):
            a.lang = q.split()[1]
            hist[0], out = sysmsg(), os.path.join(workdir, f"sol.{a.lang}")
            print(f"[lang] {a.lang}，输出→{out}")
            continue
        if q.startswith("tests "):
            a.tests = q.split()[1]
            tests = load_tests(a.tests)
            print(f"[tests] {a.tests} 共 {len(tests)} 对")
            continue
        if q.startswith("save "):
            out = q.split()[1]
            print(f"[save] →{out}")
            continue
        hist.append({"role": "user", "content": q})
        for rnd in range(a.rounds):
            reply = llm(hist, 0.2)
            code = extract_code(reply)
            if not code:
                hist += [{"role": "assistant", "content": reply},
                         {"role": "user", "content": "没提取到代码块，只发一个完整代码块"}]
                continue
            ok, err = build_and_test(code, a.lang, workdir, tests, a.timeout)
            if ok:
                open(out, "w").write(code + "\n")
                print(f"[PASS] 第{rnd + 1}轮 → {out}（{len(code.splitlines())} 行）")
                hist.append({"role": "assistant", "content": f"```{a.lang}\n{code}\n```"})
                break
            print(f"[..] {err.splitlines()[0][:100]}")
            hist += [{"role": "assistant", "content": f"```{a.lang}\n{code}\n```"},
                     {"role": "user", "content": f"失败：{err}\n修复并重发完整代码。"}]
        else:
            print("[x] 本轮未修过——换个说法描述，或直接给修改思路（会话上下文已保留失败信息）")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("task", nargs="?", default=None, help="任务描述，@file 读文件；缺省进交互会话")
    ap.add_argument("-d", "--tests", default="tests", help="对拍目录 (*.in/*.out)")
    ap.add_argument("-l", "--lang", default="cpp", choices=["cpp", "py"])
    ap.add_argument("-o", "--out", default=None, help="输出文件路径")
    ap.add_argument("-r", "--rounds", type=int, default=4, help="每起点最大修复轮数")
    ap.add_argument("-t", "--timeout", type=float, default=10, help="单测试时限秒")
    a = ap.parse_args()

    if a.task is None:
        return repl(a)
    task = open(a.task[1:]).read() if a.task.startswith("@") else a.task
    if not os.path.isdir(a.tests):
        sys.exit(f"无测试目录 {a.tests}（对拍文件 *.in/*.out 放里面）")
    pairs = sorted(x for x in os.listdir(a.tests) if x.endswith(".in"))
    tests = [(os.path.join(a.tests, x), open(os.path.join(a.tests, x[:-3] + ".out")).read())
             for x in pairs]
    ensure_engine()
    print(f"[coder] task={task[:60]!r} lang={a.lang} tests={len(tests)} temps={TEMPS}")

    workdir = "/tmp/bonsai_coder"
    os.makedirs(workdir, exist_ok=True)
    for temp in TEMPS:
        code, rounds = attempt(task, a.lang, tests, temp, a.rounds, workdir, a.timeout)
        if code:
            out = a.out or f"/tmp/bonsai_coder/sol.{a.lang}"
            open(out, "w").write(code + "\n")
            print(f"[coder] PASS temp={temp} rounds={rounds} → {out} ({len(code.splitlines())} 行)")
            return
        print(f"[coder] temp={temp} 未过（{a.rounds} 轮），换起点")
    sys.exit("[coder] 全部起点失败")

if __name__ == "__main__":
    main()
