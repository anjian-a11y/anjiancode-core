#!/usr/bin/env python3
"""agent_gateway：手机遥控本机的 HTTP 网关（v2：单slot锁+重启恢复+chat+上传）。

手机经 Tailscale 连 100.x.x.x:18092，POST /sessions 派任务，
GET /sessions/{id}/events 用 SSE 实时看 agent 干活（计算在本机，结果回手机）。
复用 bonsai_agent 的 llm/run_cmd/复读保险丝/compact，自己实现会话循环推送事件。

v2（2026-10-06）：
  - ENGINE_LOCK 全局单slot锁：bonsai 引擎 -np 1，并发 llm() 同归于尽（e1 教训），
    忙时 POST /sessions /task /chat 立即 409 {"running": sid}
  - 启动恢复：扫 SESS_DIR/gw_*.json 重建 SESS（重启前 running → interrupted）
  - POST /chat：/task 的手机友好名（终态续聊，运行中 409）
  - POST /upload：{"name","b64"} → ~/inbox/，手机向本机送文件

API（token 认证：?token= 或 X-Token 头，不符 401）：
  GET    /health             状态（无需 token）
  GET    /sessions           会话列表
  POST   /sessions           {task, cwd?, timeout?} -> {id}
  GET    /sessions/{id}/events   SSE 流（status/step/final/ping）
  POST   /sessions/{id}/task | /chat   {task} 续聊（需终态，忙 409）
  GET    /sessions/{id}/result   终答
  POST   /sessions/{id}/stop     停止
  DELETE /sessions/{id}          删除
  POST   /upload             {name, b64} -> {path}

用法：
  python3 agent_gateway.py [--port 18092] [--host 0.0.0.0] [--token xxx]
"""
import argparse, base64, contextlib, glob, json, os, queue, re, secrets, sys, threading, time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from bonsai_agent import (llm, run_cmd, BASH, compact, SESS_DIR, SYS, rag_on_error,
                          MAX_STEPS, COMPACT_AT, ensure_engine, HEALTH)

HOST = "0.0.0.0"
PORT = 18092
INBOX = os.path.expanduser("~/inbox")
TOKEN = "19e325a686a868b58473247891756a83"  # 随机生成写死

ENGINE_LOCK = threading.Lock()   # 单slot引擎：同一时刻只允许一个任务生成
SESS = {}
SESS_LOCK = threading.Lock()


def log(msg):
    print(f"[{time.strftime('%F %T')}] {msg}", flush=True)


def save_session(sid):
    """每会话一个文件持久化（重启可恢复）；运行态对象（Event/Queue）不入盘。"""
    with SESS_LOCK:
        s = SESS[sid]
    os.makedirs(SESS_DIR, exist_ok=True)
    json.dump({"hist": s["hist"], "cwd": s["cwd"], "tmo": s["tmo"], "task": s["task"],
               "status": s["status"], "final": s["final"], "created": s["created"]},
              open(os.path.join(SESS_DIR, f"gw_{sid}.json"), "w"), ensure_ascii=False)


def load_sessions():
    """启动恢复：扫 gw_*.json 重建 SESS；重启时在跑的标 interrupted（手机可 /chat 续）。"""
    for f in glob.glob(os.path.join(SESS_DIR, "gw_*.json")):
        sid = os.path.basename(f)[3:-5]
        try:
            d = json.load(open(f))
        except Exception:
            continue
        if d.get("status") == "running":
            d["status"] = "interrupted"
        d["stop"] = threading.Event()
        d["events"] = queue.Queue()
        with SESS_LOCK:
            SESS[sid] = d
    if SESS:
        log(f"恢复 {len(SESS)} 个会话: " + ", ".join(
            f"{k}({v['status']})" for k, v in SESS.items()))


def new_session(task, cwd=None, tmo=120.0):
    sid = secrets.token_hex(8)
    with SESS_LOCK:
        SESS[sid] = {
            "task": task,
            "hist": [{"role": "system", "content": SYS}],
            "cwd": os.path.expanduser(cwd or os.getcwd()),
            "tmo": tmo,
            "status": "running",
            "stop": threading.Event(),
            "events": queue.Queue(),
            "final": "",
            "created": time.strftime("%F %T"),
        }
    return sid


def busy_sid():
    """当前占引擎的会话 id（无则 None）。"""
    for k, v in SESS.items():
        if v["status"] == "running":
            return k
    return None


def run_task(sid, task):
    """后台线程：跑一个任务到终答，向 events 队列推送每步事件。
    逻辑镜像 bonsai_agent.agent_loop，事件走队列供 SSE 推送。"""
    with SESS_LOCK:
        s = SESS[sid]
    s["status"] = "running"
    s["events"].put({"type": "status", "status": "running"})
    hist, cwd, tmo, stop = s["hist"], s["cwd"], s["tmo"], s["stop"]
    hist.append({"role": "user", "content": task})
    final = ""
    # 锁由 POST handler 非阻塞原子占得（防 TOCTOU：检查locked()与线程acquire间有窗口，
    # 两请求同过检查→假running实排队）；线程跑完 finally 释放，异常也不死锁
    try:
        for step in range(1, MAX_STEPS + 1):
            if stop.is_set():
                s["status"], s["final"] = "stopped", final
                s["events"].put({"type": "final", "content": final, "status": "stopped"})
                save_session(sid)
                return final
            reply, ptok, looped, trunc = "", 0, True, False
            for temp in (0.4, 0.7, 0.95):
                if stop.is_set():
                    break
                reply, ptok, looped, trunc = llm(hist, temp)
                if not looped:
                    break
            if looped:
                s["status"], s["final"] = "loop", final
                s["events"].put({"type": "final", "content": final, "status": "loop"})
                save_session(sid)
                return final
            if ptok > COMPACT_AT:
                hist = compact(hist)
                s["hist"] = hist
                save_session(sid)
                reply, ptok, looped = llm(hist, 0.4)
                if looped:
                    s["status"], s["final"] = "loop", final
                    s["events"].put({"type": "final", "content": final, "status": "loop"})
                    save_session(sid)
                    return final
            if not reply.strip():  # think 烧干零正文（1006 四败）：回灌要求直接输出，不当终答
                s["events"].put({"type": "status", "status": "empty_reply"})
                hist.append({"role": "user", "content":
                             "上一轮只有思考没有输出正文。直接给结论或下一条 bash 命令，不要只思考。"})
                s["hist"] = hist
                save_session(sid)
                continue
            m = BASH.search(reply)
            if not m:
                final = reply
                s["status"], s["final"] = "done", final
                s["events"].put({"type": "final", "content": final, "status": "done"})
                save_session(sid)
                return final
            cmd = m.group(1).strip()
            out = run_cmd(cmd, cwd, tmo)
            rag = rag_on_error(out)
            hist.append({"role": "assistant", "content": reply})
            hist.append({"role": "user", "content": f"执行结果：\n{out}" +
                         (f"\n\n[rag_code 错误自动检索·命中参考]\n{rag}" if rag else "")})
            s["hist"] = hist
            save_session(sid)
            s["events"].put({"type": "step", "step": step, "cmd": cmd, "output": out})
    except Exception as e:                   # 引擎断流等异常：标 error 释放锁（否则假死 busy）
        s["status"], s["final"] = "error", str(e)
        s["events"].put({"type": "final", "content": str(e), "status": "error"})
        save_session(sid)
    finally:
        ENGINE_LOCK.release()
    s["status"], s["final"] = "maxsteps", final
    s["events"].put({"type": "final", "content": final, "status": "maxsteps"})
    save_session(sid)
    return final


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _auth(self):
        """token 认证：?token= 或 X-Token 头，不符 401。"""
        tok = self.headers.get("X-Token", "")
        if not tok:
            q = urlparse(self.path).query
            for part in q.split("&"):
                if part.startswith("token="):
                    tok = part.split("=", 1)[1]
                    break
        return bool(TOKEN) and tok == TOKEN

    def _json(self, data, code=200):
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode())

    def _read_body(self):
        ln = int(self.headers.get("Content-Length", 0) or 0)
        return json.loads(self.rfile.read(ln) or b"{}")

    def _engine_ok(self):
        try:
            urllib.request.urlopen(HEALTH, timeout=3).read()
            return True
        except Exception:
            return False

    def do_GET(self):
        p = urlparse(self.path).path
        if p == "/health":
            self._json({"status": "ok", "engine": self._engine_ok(),
                        "sessions": len(SESS), "running": busy_sid(),
                        "time": time.strftime("%F %T")})
            return
        if p == "/sessions":
            if not self._auth():
                self._json({"error": "unauthorized"}, 401); return
            self._json([{"id": k, "status": v["status"], "task": v["task"],
                         "cwd": v["cwd"], "created": v["created"]}
                        for k, v in SESS.items()])
            return
        m = re.match(r"/sessions/([^/]+)/events$", p)
        if m:
            self.sse_events(m.group(1)); return
        m = re.match(r"/sessions/([^/]+)/result$", p)
        if m:
            s = SESS.get(m.group(1))
            if not s:
                self._json({"error": "not found"}, 404); return
            self._json({"id": m.group(1), "status": s["status"], "final": s["final"]})
            return
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        p = urlparse(self.path).path
        if p == "/sessions":
            if not self._auth():
                self._json({"error": "unauthorized"}, 401); return
            if not ENGINE_LOCK.acquire(blocking=False):   # 原子占锁（锁随后由 run_task 线程释放）
                self._json({"error": "busy", "running": busy_sid()}, 409); return
            body = self._read_body()
            task = (body.get("task") or "").strip()
            if not task:
                ENGINE_LOCK.release()
                self._json({"error": "task required"}, 400); return
            sid = new_session(task, body.get("cwd"), float(body.get("timeout", 120)))
            threading.Thread(target=run_task, args=(sid, task), daemon=True).start()
            self._json({"id": sid, "status": "running"})
            return
        m = re.match(r"/sessions/([^/]+)/(?:task|chat)$", p)   # /chat：手机友好名
        if m:
            sid = m.group(1)
            s = SESS.get(sid)
            if not s:
                self._json({"error": "not found"}, 404); return
            if s["status"] == "running":
                self._json({"error": "busy", "running": sid}, 409); return
            if not ENGINE_LOCK.acquire(blocking=False):   # 原子占锁（锁随后由 run_task 线程释放）
                self._json({"error": "busy", "running": busy_sid()}, 409); return
            body = self._read_body()
            task = (body.get("task") or "").strip()
            if not task:
                ENGINE_LOCK.release()
                self._json({"error": "task required"}, 400); return
            s["status"] = "running"
            s["events"] = queue.Queue()          # 新一轮事件流
            s["events"].put({"type": "status", "status": "running"})
            threading.Thread(target=run_task, args=(sid, task), daemon=True).start()
            self._json({"id": sid, "status": "running"})
            return
        m = re.match(r"/sessions/([^/]+)/stop$", p)
        if m:
            s = SESS.get(m.group(1))
            if not s:
                self._json({"error": "not found"}, 404); return
            s["stop"].set()
            self._json({"id": m.group(1), "status": "stopping"})
            return
        if p == "/upload":
            if not self._auth():
                self._json({"error": "unauthorized"}, 401); return
            body = self._read_body()
            name = os.path.basename(body.get("name") or "").strip()
            b64 = body.get("b64") or ""
            if not name or not b64:
                self._json({"error": "name and b64 required"}, 400); return
            os.makedirs(INBOX, exist_ok=True)
            path = os.path.join(INBOX, name)
            open(path, "wb").write(base64.b64decode(b64))
            self._json({"path": path, "size": os.path.getsize(path)})
            return
        self._json({"error": "not found"}, 404)

    def do_DELETE(self):
        m = re.match(r"/sessions/([^/]+)$", urlparse(self.path).path)
        if m:
            sid = m.group(1)
            with SESS_LOCK:
                s = SESS.pop(sid, None)
            if s is None:
                self._json({"error": "not found"}, 404); return
            if s["status"] == "running":
                s["stop"].set()
            try:
                os.remove(os.path.join(SESS_DIR, f"gw_{sid}.json"))
            except FileNotFoundError:
                pass
            self._json({"id": sid, "removed": True})
            return
        self._json({"error": "not found"}, 404)

    def sse_events(self, sid):
        s = SESS.get(sid)
        if not s:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        closed = False
        def send(ev):
            nonlocal closed
            try:
                self.wfile.write(f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode())
                self.wfile.flush()
            except Exception:
                closed = True
        send({"type": "status", "status": s["status"]})
        while not closed:
            try:
                ev = s["events"].get(timeout=1.0)
            except queue.Empty:
                send({"type": "ping"})
                if s["status"] in ("done", "stopped", "loop", "maxsteps", "interrupted", "error"):
                    break
                continue
            send(ev)
            if ev.get("type") == "final":
                break


def main():
    global TOKEN, PORT, HOST
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--host", default=HOST)
    ap.add_argument("--token", default=None)
    a = ap.parse_args()
    if a.token:
        TOKEN = a.token
    PORT, HOST = a.port, a.host
    ensure_engine()
    load_sessions()
    log(f"agent_gateway v2 启动 host={HOST} port={PORT}")
    log(f"TOKEN={TOKEN}")
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
    log("退出")


if __name__ == "__main__":
    main()
