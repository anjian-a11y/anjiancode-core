"""bonsai agent 的 OpenAI server 壳（18090）：手机 Chatbox 干活档
- import bonsai_agent 全套：SYS 工具教学 / agent_loop 回灌循环 / danger 无人值守机械闸
- 会话 key = messages 前缀 hash（Chatbox 每轮带全量历史，前缀稳定即同会话）
- 会话存内存（含执行结果回灌细节，Chatbox 只见终答），服务重启即新会话
- stream=true：干活期间 20s ': ping' SSE 心跳防手机断连，终答假流式吐出
- 进度可看：journalctl --user -u agent-server -f（agent_loop 全程回显）
"""
import concurrent.futures as cf
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.expanduser("~/lrn/ai"))
import bonsai_agent as ba  # noqa: E402

import httpx  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.responses import JSONResponse, StreamingResponse  # noqa: E402

CWD = os.path.expanduser("~/lrn")
CMD_TMO = 180
MODEL = os.path.expanduser("~/bigdata/gguf_dl/Ternary-Bonsai-2-27B-PTQ1_0.gguf")
BONSAI = "http://127.0.0.1:18087"

sessions = {}
_pool = cf.ThreadPoolExecutor(2)
app = FastAPI()


def _sess_key(msgs):
    return hashlib.sha1(json.dumps(
        [{"role": m["role"], "content": m["content"]} for m in msgs[:-1]],
        ensure_ascii=False).encode()).hexdigest()[:12]


@app.post("/v1/chat/completions")
def chat(body: dict):
    msgs = [m for m in body.get("messages", [])
            if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)]
    if not msgs or msgs[-1]["role"] != "user":
        return JSONResponse({"error": "need user message"}, status_code=400)

    key = _sess_key(msgs)
    if key in sessions:
        hist = sessions[key]["hist"]
    else:
        hist = [{"role": "system", "content": ba.SYS}] + \
               [{"role": m["role"], "content": m["content"]} for m in msgs[:-1]]
    hist = hist + [{"role": "user", "content": msgs[-1]["content"]}]

    fut = _pool.submit(ba.agent_loop, hist, CWD, CMD_TMO)

    def done_hist():
        h = fut.result(timeout=3600)
        sessions[key] = {"hist": h, "ts": time.time()}
        return h

    if not body.get("stream"):
        ans = done_hist()[-1]["content"]
        return {"id": "ag", "object": "chat.completion", "created": int(time.time()),
                "model": MODEL,
                "choices": [{"index": 0,
                             "message": {"role": "assistant", "content": ans},
                             "finish_reason": "stop"}]}

    def gen():
        yield ('data: {"id":"ag","object":"chat.completion.chunk","model":"%s",'
               '"choices":[{"index":0,"delta":{"role":"assistant"},"finish_reason":null}]}\n\n'
               % MODEL)
        while True:
            try:
                fut.result(timeout=20)
                break
            except cf.TimeoutError:
                yield ": ping\n\n"
        ans = done_hist()[-1]["content"]
        for i in range(0, max(len(ans), 1), 48):
            c = json.dumps(ans[i:i + 48])[1:-1]
            yield ('data: {"id":"ag","object":"chat.completion.chunk","model":"%s",'
                   '"choices":[{"index":0,"delta":{"content":"%s"},"finish_reason":null}]}\n\n'
                   % (MODEL, c))
        yield ('data: {"id":"ag","object":"chat.completion.chunk","model":"%s",'
               '"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n' % MODEL)
        yield "data: [DONE]\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/v1/models")
def models():
    r = httpx.get(f"{BONSAI}/v1/models", timeout=10)
    return JSONResponse(json.loads(r.content))
