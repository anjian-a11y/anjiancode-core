#!/usr/bin/env python3
"""bonsai 中转代理 18089：正文工具标记 <-> OpenAI tool_calls 双向翻译。

上游 bonsai 引擎 @18087（工具文法缺陷，只能正文吐标记）；下游 ZCode 等
OpenAI 兼容客户端（期望结构化 tool_calls 字段）。本层只做结构翻译不判语义。

流式直通：reasoning/content 逐 delta 转发（真打字机），content 经标记状态机
边缘检测（直通模式保留 len(TOOL_TAG)-1 尾巴防跨块截断），遇 <tool_call> 切
缓冲段、闭合即转结构化帧。非流式分支全缓冲属协议本性。
"""
import json
import re
import sys
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UP = "http://127.0.0.1:18087"
PORT = 18190

TOOL_TAG = "<tool_call>"
TOOL_END = "</tool_call>"
TOOL_KV_RE = re.compile(r"<tool_call>\s*<function=(\w+)>(.*?)</tool_call>", re.S)
# shortcut: 参数值内含 <parameter= 等标签字面量会截断, 教学侧主推 JSON 格式规避
PARAM_RE = re.compile(
    r"<parameter=(\w+)>\s*(.*?)(?=<parameter=|</parameter>|</function>|</tool_call>|$)", re.S)


def _scan_json(s, j):
    """从 s[j]='{' 起 balanced-brace 扫描，返回 JSON 串终点或 -1。"""
    depth, k, instr, esc = 0, j, False, False
    while k < len(s):
        ch = s[k]
        if esc:
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == '"':
            instr = not instr
        elif not instr and ch == "{":
            depth += 1
        elif not instr and ch == "}":
            depth -= 1
            if depth == 0:
                return k
        k += 1
    return -1


def _repair_raw_json(raw):
    """JSON 字符串段内的裸控制符转义后重试（模型吐多行 content 常见）。"""
    out, instr, esc = [], False, False
    for ch in raw:
        if esc:
            out.append(ch)
            esc = False
        elif ch == "\\":
            out.append(ch)
            esc = True
        elif ch == '"':
            instr = not instr
            out.append(ch)
        elif instr and ch == "\n":
            out.append("\\n")
        elif instr and ch == "\t":
            out.append("\\t")
        elif instr and ch == "\r":
            pass
        else:
            out.append(ch)
    return "".join(out)


def parse_tool_calls(text):
    calls, cleaned = [], text
    # JSON 风格：<tool_call>{...}</tool_call>，balanced 扫描防值内 } 截断/跨块吞并
    while True:
        i = cleaned.find(TOOL_TAG)
        if i < 0:
            break
        j = cleaned.find("{", i)
        k = _scan_json(cleaned, j) if 0 <= j else -1
        if k < 0:
            break
        e = cleaned.find(TOOL_END, k)
        seg = cleaned[i:e + len(TOOL_END)] if e > 0 else cleaned[i:k + 1]
        try:
            obj = json.loads(cleaned[j:k + 1])
        except json.JSONDecodeError:
            try:
                obj = json.loads(_repair_raw_json(cleaned[j:k + 1]))
            except json.JSONDecodeError:
                sys.stderr.write("[proxy] JSON fail raw=%r\n" % cleaned[j:k + 1][:300])
                break
        calls.append((obj.get("name", ""), obj.get("arguments") or {}))
        cleaned = cleaned.replace(seg, "", 1)
    # 回退：键值风格 <function=NAME><parameter=K>V...
    for m in TOOL_KV_RE.finditer(cleaned):
        args = {pm.group(1): pm.group(2).strip() for pm in PARAM_RE.finditer(m.group(2))}
        calls.append((m.group(1), args))
        cleaned = cleaned.replace(m.group(0), "")
    return calls, cleaned.strip()


class _StreamSplit:
    """流式标记状态机：feed 逐块喂正文，yield ("content", s)/("tool", (name, args))。"""

    def __init__(self):
        self.mode, self.hold = "direct", ""

    def feed(self, c):
        self.hold += c
        while True:
            if self.mode == "direct":
                i = self.hold.find(TOOL_TAG)
                if i < 0:
                    safe = len(self.hold) - len(TOOL_TAG) + 1
                    if safe > 0:
                        yield "content", self.hold[:safe]
                        self.hold = self.hold[safe:]
                    return
                if i:
                    yield "content", self.hold[:i]
                self.hold = self.hold[i + len(TOOL_TAG):]
                self.mode = "tool"
            else:
                e = self.hold.find(TOOL_END)
                if e < 0:
                    return
                seg = TOOL_TAG + self.hold[:e] + TOOL_END
                self.hold = self.hold[e + len(TOOL_END):]
                self.mode = "direct"
                calls, cleaned = parse_tool_calls(seg)
                for nm, a in calls:
                    yield "tool", (nm, a)
                if cleaned:
                    yield "content", cleaned

    def close(self):
        if self.mode == "direct":
            if self.hold:
                yield "content", self.hold
        else:
            seg = TOOL_TAG + self.hold
            calls, cleaned = parse_tool_calls(seg)
            if not calls and cleaned == seg:  # 未闭合 JSON 截断：补尾 } 再试一次
                calls, cleaned = parse_tool_calls(seg + "}")
            for nm, a in calls:
                yield "tool", (nm, a)
            if cleaned:
                yield "content", cleaned
        self.hold = ""


def build_teaching(tools):
    lines = ["", "# 可用工具", ""]
    for t in tools:
        f = t.get("function", {})
        props = (f.get("parameters") or {}).get("properties") or {}
        req = set((f.get("parameters") or {}).get("required") or [])
        lines.append("- %s: %s" % (f.get("name", ""), f.get("description", "")))
        if props:
            sig = ", ".join("%s(%s%s)" % (k, v.get("type", "any"),
                            ", 必填" if k in req else "") for k, v in props.items())
            lines.append("  参数: %s" % sig)
    lines += ["", '调用工具时输出（一次一个，等 <tool_result> 返回后再继续）：',
              '<tool_call>{"name": "工具名", "arguments": {"参数": "值"}}</tool_call>',
              '警告：command 里嵌 python 源码时，python 字符串字面量内的换行必须写 \\\\n（JSON 双转义）；只写 \\n 会变成真换行导致 SyntaxError。复杂补丁优先写临时 .py 文件再执行，不要在 -c/heredoc 里嵌多行字符串。']
    return "\n".join(lines)


def translate_request(body):
    tools = body.pop("tools", None)
    body.pop("tool_choice", None)
    out, pend = [], []
    for m in body.get("messages", []):
        role = m.get("role")
        if role == "assistant" and m.get("tool_calls"):
            parts = [m.get("content") or ""]
            for tc in m["tool_calls"]:
                fn = tc.get("function", {})
                parts.append('<tool_call>{"name": %s, "arguments": %s}</tool_call>' % (
                    json.dumps(fn.get("name", ""), ensure_ascii=False),
                    json.dumps(fn.get("arguments") or {}, ensure_ascii=False)))
            m = {"role": "assistant", "content": "\n".join(parts)}
        elif role == "tool":
            pend.append("<tool_result for=%s>\n%s\n</tool_result>" % (
                m.get("tool_call_id", ""), m.get("content", "")))
            m = None
        if m is not None:
            if pend:
                out.append({"role": "user", "content": "\n".join(pend)})
                pend = []
            out.append(m)
    if pend:
        out.append({"role": "user", "content": "\n".join(pend)})
    if tools and out:
        if out[0].get("role") == "system":
            out[0]["content"] = (out[0].get("content") or "") + build_teaching(tools)
        else:
            out.insert(0, {"role": "system", "content": build_teaching(tools)})
    body["messages"] = out
    # ZCode 默认 max_tokens=4096 会掐思考（1026 实证：think 15810 字符 length 截断=思考突然停止）；提底
    if not body.get("max_tokens") or body["max_tokens"] < 8192:
        body["max_tokens"] = 8192
    return body


def upstream_chat(body):
    body = dict(body)
    body["stream"] = True
    req = urllib.request.Request(UP + "/v1/chat/completions",
                                 data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    content, reasoning, finish = "", "", ""
    with urllib.request.urlopen(req, timeout=300) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            try:
                d = json.loads(line[6:])
            except json.JSONDecodeError:
                continue
            for ch in d.get("choices", []):
                delta = ch.get("delta") or {}
                if delta.get("content"):
                    content += delta["content"]
                if delta.get("reasoning_content"):
                    reasoning += delta["reasoning_content"]
                if ch.get("finish_reason"):
                    finish = ch["finish_reason"]
    return content, reasoning, finish


class Proxy(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *a):
        pass

    def _relay(self, resp_bytes, ctype="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(resp_bytes)))
        self.end_headers()
        self.wfile.write(resp_bytes)

    def do_GET(self):
        try:
            with urllib.request.urlopen(UP + self.path, timeout=30) as r:
                self._relay(r.read(), r.headers.get("Content-Type", "application/json"))
        except Exception as e:
            self._relay(json.dumps({"error": str(e)}).encode())

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        if not self.path.rstrip("/").endswith("chat/completions"):
            req = urllib.request.Request(UP + self.path, data=raw,
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=300) as r:
                    self._relay(r.read(), r.headers.get("Content-Type", "application/json"))
            except Exception as e:
                self._relay(json.dumps({"error": str(e)}).encode())
            return
        t0 = time.time()
        raw_body = json.loads(raw)
        body = translate_request(raw_body)
        model = raw_body.get("model", "bonsai")
        cid, created = "chatcmpl-proxy-%d" % int(time.time() * 1000), int(time.time())

        def chunk(delta, finish=None):
            return ("data: " + json.dumps(
                {"id": cid, "object": "chat.completion.chunk", "created": created,
                 "model": model, "choices": [{"index": 0, "delta": delta,
                                              "finish_reason": finish}]},
                ensure_ascii=False) + "\n\n").encode()

        if not raw_body.get("stream"):
            content, reasoning, up_finish = upstream_chat(body)
            calls, text = parse_tool_calls(content)
            sys.stderr.write("[proxy] msgs=%d think=%d buf=%r calls=%s finish=%s %.1fs\n" % (
                len(body["messages"]), len(reasoning), content[:400],
                [c[0] for c in calls], up_finish, time.time() - t0))
            msg = {"role": "assistant", "content": text}
            if reasoning:
                msg["reasoning_content"] = reasoning
            if calls:
                msg["tool_calls"] = [
                    {"id": "call_%d_%d" % (created, i), "type": "function",
                     "function": {"name": nm, "arguments": json.dumps(a, ensure_ascii=False)}}
                    for i, (nm, a) in enumerate(calls)]
            self._relay(json.dumps({"id": cid, "object": "chat.completion",
                                    "created": created, "model": model,
                                    "choices": [{"index": 0, "message": msg,
                                                 "finish_reason": "tool_calls" if calls else (up_finish or "stop")}]},
                                   ensure_ascii=False).encode())
            return

        body["stream"] = True
        req = urllib.request.Request(UP + "/v1/chat/completions",
                                     data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        self.wfile.write(chunk({"role": "assistant", "content": ""}))
        sp, calls_n = _StreamSplit(), 0

        def emit(ev, val):
            nonlocal calls_n
            if ev == "tool":
                self.wfile.write(chunk({"tool_calls": [
                    {"index": calls_n, "id": "call_%d_%d" % (created, calls_n), "type": "function",
                     "function": {"name": val[0],
                                  "arguments": json.dumps(val[1], ensure_ascii=False)}}]}))
                calls_n += 1
            else:
                self.wfile.write(chunk({"content": val}))

        think_n, up_finish = 0, ""
        with urllib.request.urlopen(req, timeout=300) as r:
            for rawline in r:
                line = rawline.decode("utf-8", "replace").strip()
                if not line.startswith("data: ") or line == "data: [DONE]":
                    continue
                try:
                    d = json.loads(line[6:])
                except json.JSONDecodeError:
                    continue
                for ch in d.get("choices", []):
                    delta = ch.get("delta") or {}
                    if ch.get("finish_reason"):
                        up_finish = ch["finish_reason"]
                    rc = delta.get("reasoning_content")
                    if rc:
                        think_n += len(rc)
                        self.wfile.write(chunk({"reasoning_content": rc}))
                    c = delta.get("content")
                    if not c:
                        continue
                    for ev, val in sp.feed(c):
                        emit(ev, val)
                self.wfile.flush()
        for ev, val in sp.close():
            emit(ev, val)
        self.wfile.write(chunk({}, "tool_calls" if calls_n else (up_finish or "stop")))
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()
        sys.stderr.write("[proxy-stream] msgs=%d think=%d calls=%d %.1fs\n" % (
            len(body["messages"]), think_n, calls_n, time.time() - t0))
        self.close_connection = True


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Proxy).serve_forever()
