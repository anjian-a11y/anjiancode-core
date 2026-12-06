#!/usr/bin/env python3
"""本地多层混淆 Python 解码 agent（qwen3.6:35b MoE + run_python 沙箱工具）
用法: python3 deobf.py 混淆文件.py [更多文件...]
      cat x.py | python3 deobf.py -
说明: 字节层变换（base64/zlib/chr 数组）由沙箱真实执行，模型负责手法识别与还原。
      全程 think:false——实验证明 qwen3.6 的 think+tools 同开会正文输出为空。
"""
import json, os, re, subprocess, sys, time, urllib.request

MODEL = os.environ.get("DEOBF_MODEL", "qwen3.6:35b")
API = "http://localhost:11434/api/chat"
MAX_ROUNDS = 10

TOOLS = [{"type": "function", "function": {
    "name": "run_python",
    "description": "在本地沙箱执行任意 Python 代码并返回 stdout。用于 base64/zlib/chr 数组等逐层解码、运行代码验证结果。code 必须是完整的 Python 源码字符串。",
    "parameters": {"type": "object",
        "properties": {"code": {"type": "string", "description": "完整 Python 源码"}},
        "required": ["code"]}}}]

def chat(messages, tools=None):
    payload = {"model": MODEL, "stream": False, "think": False,
               "options": {"num_predict": 8192, "num_ctx": 16384}, "messages": messages}
    if tools: payload["tools"] = tools
    req = urllib.request.Request(API, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=900))["message"]

def run_py(code):
    try:
        r = subprocess.run(["python3", "-c", code], capture_output=True, text=True,
                           timeout=20, cwd="/tmp")
        out = (r.stdout or "") + (("\n[stderr]" + r.stderr) if r.stderr.strip() else "")
        return out[:4000] or "(no output)"
    except subprocess.TimeoutExpired:
        return "ERROR: timeout(20s)"
    except Exception as e:
        return f"ERROR: {e}"

def as_str(c):
    if isinstance(c, str): return c
    if isinstance(c, dict):  # 模型偶发把 code 包成对象，取字符串字段
        return next((v for v in c.values() if isinstance(v, str)), json.dumps(c, ensure_ascii=False))
    return json.dumps(c, ensure_ascii=False)

def code_arg(fn):
    raw = fn.get("arguments")
    if isinstance(raw, str):
        try: raw = json.loads(raw)
        except Exception: return raw
    if isinstance(raw, dict):  # ollama 可能直接给已解析对象
        return as_str(raw.get("code", ""))
    return as_str(raw)

def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__); return
    srcs = [sys.stdin.read() if p == "-" else open(p).read() for p in sys.argv[1:]]
    code = "\n\n# ===== 下一个文件 =====\n\n".join(srcs)
    open("/tmp/deobf_src.py", "w").write(code)  # 供沙箱直接读取，避免模型抄写出错
    messages = [
        {"role": "system", "content":
            "你是混淆代码分析 agent。铁律：任何关于字节层内容/运行结果的结论，必须先用 run_python 工具真实执行验证。"
            "未经工具验证的'最终报告'一律无效。你的第一动作永远是调用工具逐层解码，而不是写分析。"},
        {"role": "user", "content":
        "这是多层混淆的 Python 代码。你有 run_python 工具（沙箱执行 Python，结果真实可信）。"
        "重要策略：字节层变换（base64 解码、zlib 解压、chr/bytes 数组还原）绝不要心算，必须调工具真实执行；"
        "想看某层源码就先 print 再决定下一步。特别警惕：数据看似非法（如含非 hex 字符、乱码）往往正是某层变换的伪装，"
        "先解码再判断合法性，切勿凭肉眼断言'代码损坏/无法运行'。给出最终报告前必须至少实际执行过一次完整解码链。"
        "关键技巧：混淆源码已保存在 /tmp/deobf_src.py，沙箱中用 open('/tmp/deobf_src.py').read() 获取原文，"
        "严禁在代码里重新抄写其中的长字符串（抄写必出错）。推荐技巧：用猴子补丁拦截 exec 逐层捕获载荷，"
        "例如 import builtins; _c=[]; _e=builtins.exec; builtins.exec=lambda s,g=None,l=None:(_c.append(s), _e(s,g,l))[1]; "
        "exec(open('/tmp/deobf_src.py').read())，然后 print(_c[0]) 即可拿到下一层源码（注意先备份 builtins.exec）。"
        "切勿用 find/rfind 手工切割长字符串（极易把相邻源码切进来造成污染）。"
        "每解出一层中间结果，立即写入 /tmp 文件（如 /tmp/deobf_layer1.py）并在下轮直接读取复用，不要重复解码。逐层剥开后一次性给出完整最终报告：\n"
        "1) 从外到内每层混淆手法；2) 最内层等价可读代码；3) 功能说明；4) 精确运行结果（含全部输出数值）。\n\n"
        "```python\n" + code + "\n```"}]
    t0 = time.time(); last_out = ""; used_tools = False; nudged = 0
    for i in range(1, MAX_ROUNDS + 1):
        m = chat(messages, TOOLS)
        dbg = ' '.join((m.get("content") or "")[:150].split())
        print(f"[r{i} dbg ] tool_calls={bool(m.get('tool_calls'))} len={len(m.get('content') or '')} | {dbg}", flush=True)
        if m.get("tool_calls"):
            used_tools = True
            messages.append(m)
            for tc in m["tool_calls"]:
                c = code_arg(tc["function"])
                print(f"[r{i} tool] {' '.join(c[:160].split())}", flush=True)
                out = run_py(c); last_out = out
                print(f"[r{i} out ] {' '.join(out[:200].split())}", flush=True)
                messages.append({"role": "tool", "content": out, "tool_name": tc["function"]["name"]})
            continue
        c = m.get("content") or ""
        # qwen3.6 常不发真 tool_calls，而是把代码写进 content 的 markdown 块——抢救执行
        # 注意：已用过真工具后，报告里的代码块只是展示，不再抢救（否则报告永远交不了卷）
        blocks = []
        if not used_tools:
            blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", c, re.S)
            if not blocks:  # 未闭合的块（模型常抄到一半停笔）也抢救
                m2 = re.search(r"```(?:python|py)?\s*\n(.+)$", c, re.S)
                if m2 and len(m2.group(1).strip()) > 100: blocks = [m2.group(1)]
            blocks = [b for b in blocks if len(b.strip()) > 40]
        if blocks:
            messages.append(m)
            for b in blocks[:2]:
                print(f"[r{i} md-exec] {' '.join(b[:160].split())}", flush=True)
                out = run_py(b); last_out = out; used_tools = True
                print(f"[r{i} out    ] {' '.join(out[:200].split())}", flush=True)
                messages.append({"role": "tool", "content": out, "tool_name": "run_python"})
            continue
        if len(c) > 200:  # 完整回答
            if used_tools or nudged >= 2:
                print("\n" + c)
                print(f"\n== done {time.time()-t0:.0f}s ==")
                return
            nudged += 1  # 未验证的"自信报告"不许直接交卷，强制验证（最多 2 次）
            messages.append({"role": "assistant", "content": c})
            messages.append({"role": "user", "content":
                "你的回答未经任何工具验证，结论很可能错误（上轮你甚至抄错了常量）。这不是分析题，是执行题："
                "现在就调用 run_python，把混淆代码逐层解码并真实运行，用 print 输出中间结果。"
                "数据看似非法（非 hex 字符/乱码）常是 rot13 等变换的伪装，先解码再判断。只接受附带真实工具输出的报告。"})
        messages.append({"role": "assistant", "content": c or "(空)"})  # 太短/空 → 追问
        messages.append({"role": "user", "content":
            "你上一轮没有发出任何工具调用（或回复为空）。请立即调用 run_python 继续执行下一步解码/运行；"
            "只有当全部解码与执行已完成时，才一次性给出完整最终报告（每层手法、内层可读代码、功能、精确运行结果）。"})
    if last_out:  # 轮次耗尽兜底：保留完整对话上下文，追加强制收尾指令
        print("[fallback] 轮次耗尽，基于已有上下文收尾…", flush=True)
        messages.append({"role": "user", "content":
            "轮次已耗尽，现在必须交卷。以上是你此前多轮的真实工具执行记录。最后工具输出：\n\n```\n"
            + last_out + "\n```\n"
            "注意：源码第一行已 import D（codecs.decode），密钥/各层中间结果以你此前工具输出为准，"
            "禁止心算字节值。请立即给出最终报告：1) 每层混淆手法；2) 最内层等价可读代码；"
            "3) 功能说明；4) 精确运行结果（以工具输出为准，未执行到的部分如实说明）。"})
        print("\n" + chat(messages).get("content", ""))
    print(f"\n== {time.time()-t0:.0f}s ==")

if __name__ == "__main__":
    main()
