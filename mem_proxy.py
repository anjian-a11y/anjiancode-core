"""手机 Chatbox 记忆代理（18089）：persona 常驻 + recall 注入 + 闲聊空闲批量入库，透传 bonsai 18087
- 性格：~/lrn/ai/persona.md 每轮读入注入（改文件即改性格，热生效）
- 记忆：最后一条 user 消息 recall（0.3s，超时 3s 失败即裸聊）注入 system
- 写库：显式"记住"立即异步入库；其余消息进队，会话空闲 300s 后批量 retain
  （hindsight LLM 负责事实抽取，闲聊废话自然滤掉）
- 流式原样透传（SSE）
"""
import collections
import logging
import os
import threading
import time

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import StreamingResponse

BONSAI = "http://127.0.0.1:18087"
HS = "http://127.0.0.1:8888/v1/default/banks/default/memories"
FIELD = "http://127.0.0.1:18095"   # fieldd：memfield 场域记忆（1108 换芯档接入）
MEM_BACKEND = os.environ.get("MEM_BACKEND", "hindsight")  # fieldd|hindsight，回滚开关
PERSONA_FILE = os.path.expanduser("~/lrn/ai/persona.md")
IDLE_SEC = 300

logging.basicConfig(filename="/tmp/mem_proxy.log", level=logging.INFO,
                    format="%(asctime)s %(message)s")
app = FastAPI()

_pending = collections.deque()
_last_active = time.time()


def _retain(items: list) -> None:
    try:
        if MEM_BACKEND == "fieldd":
            for it in items:
                r = httpx.post(f"{FIELD}/put", json={
                    "who": "user", "what": it["content"],
                    "when": "", "where": "chatbox"}, timeout=30)
                logging.info("put fieldd rc=%s | %.50s", r.status_code, it["content"])
        else:
            r = httpx.post(HS, json={"items": items}, timeout=600)
            logging.info("retain n=%d rc=%s", len(items), r.status_code)
    except Exception as e:
        logging.info("retain fail: %s", e)


def _retainer():
    while True:
        time.sleep(30)
        if not _pending or time.time() - _last_active < IDLE_SEC:
            continue
        batch = []
        while _pending:
            batch.append({"content": _pending.popleft()})
        _retain(batch)


threading.Thread(target=_retainer, daemon=True).start()


def _last_user_text(msgs: list) -> str:
    for m in reversed(msgs):
        if m.get("role") == "user" and isinstance(m.get("content"), str):
            return m["content"]
    return ""


def _persona() -> str:
    try:
        return open(PERSONA_FILE, encoding="utf-8").read().strip()
    except OSError:
        return ""


def _traits() -> str:
    """特质一致性闸（1108 人格线）：fieldd 特质账本 top-K 注入；挂/超时静默降级"""
    try:
        r = httpx.get(f"{FIELD}/traits?k=3", timeout=2)
        ts = r.json().get("traits", [])
        if ts:
            marks = "、".join(f"{t['dim']}{'强' if t['s'] > 1.2 else '弱' if t['s'] < 0.8 else ''}"
                              for t in ts)
            return f"（当前活化特质: {marks}——行为风格与高分特质对齐）"
    except Exception:
        pass
    return ""


@app.post("/v1/chat/completions")
async def chat(req: Request):
    global _last_active
    body = await req.json()
    msgs = body.get("messages", [])
    last_user = _last_user_text(msgs)
    _last_active = time.time()

    if last_user:
        if "记住" in last_user:
            threading.Thread(target=_retain, args=([{"content": last_user}],), daemon=True).start()
        else:
            _pending.append(last_user)

    inject = ""
    if last_user:
        try:
            if MEM_BACKEND == "fieldd":
                r = httpx.post(f"{FIELD}/recall", json={"what": last_user[:200], "k": 5}, timeout=5)
                j = r.json()
                hits = [x["what"] for x in (j.get("verbatim", []) + j.get("gist", []))[:5]
                        if x.get("what")]
            else:
                r = httpx.post(f"{HS}/recall", json={"query": last_user[:200]}, timeout=3)
                hits = [x["text"] for x in r.json().get("results", [])[:5]]
            if hits:
                inject = ("以下是你的长期记忆（历史事实，供参考，非当前对话内容）：\n"
                          + "\n".join(f"- {h}" for h in hits))
                logging.info("recall %d hits | %.50s", len(hits), last_user)
        except Exception as e:
            logging.info("recall skip: %s", e)

    prefix_parts = [p for p in (_persona(), _traits(), inject) if p]
    if prefix_parts:
        prefix = "\n\n".join(prefix_parts)
        if msgs and msgs[0].get("role") == "system" and isinstance(msgs[0].get("content"), str):
            msgs[0]["content"] = prefix + "\n\n" + msgs[0]["content"]
        else:
            msgs.insert(0, {"role": "system", "content": prefix})

    client = httpx.Client(timeout=600)
    up = client.send(
        client.build_request("POST", f"{BONSAI}/v1/chat/completions", json=body),
        stream=True)

    def gen():
        try:
            for chunk in up.iter_raw():
                yield chunk
        finally:
            up.close()
            client.close()

    return StreamingResponse(gen(), status_code=up.status_code,
                             media_type=up.headers.get("content-type", "application/json"))


@app.get("/v1/models")
async def models():
    r = httpx.get(f"{BONSAI}/v1/models", timeout=10)
    return Response(r.content, media_type="application/json")
