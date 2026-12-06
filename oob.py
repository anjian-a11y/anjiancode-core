#!/usr/bin/env python3
"""带外（OOB）回调信箱：盲 XXE / 盲 SSRF / 盲 SQLi / 反序列化探测的回连信箱。

后端两路并存，回连 JSON 行格式一致（t/ip/method/path/ua/q），消费端无感：
  interactsh（默认）：projectdiscovery 官方公共 server（oast.pro 等，免自建）。本地
    bin/interactsh-client 常驻子进程长轮询（进程须存活才能收事件），事件 -json -o
    run/oob_interactsh.jsonl 落盘，域 -psf run/oob_interactsh.payload 落盘。
    new 复用存活进程的域（同 webhook bin 复用语义）；进程死则重启换新域（旧 jsonl 轮转 .prev）。
  webhook.site（兜底）：原行为不变（new 建 bin / poll 拉 /token/<uuid>/requests）。
    interactsh 初始化失败自动降级 webhook 并打 stderr 提示。
  选择：--backend interactsh|webhook > OOB_BACKEND env > 默认 interactsh。

用法（CLI 形态不变）：
  ./oob.py new [--tag x] [--backend b]   生成回调 URL；stdout 只打 URL 一行（shell 捕获/模型直读）
  ./oob.py poll [--wait N]               列全部回连（JSON 行）；--wait N 先等 N 秒再查一次
                                         （interactsh 守护 5s 一轮拉取，--wait 建议 ≥10）

状态：run/oob_state.json（backend / uuid / interactsh{pid,domain,...} / history）。
停 interactsh 守护：pkill -f interactsh-client（下次 new 自动重启换新域）。
典型链路：U=$(./oob.py new --tag xxe) → payload 塞 ${U}/xxe.dtd → ./oob.py poll --wait 60。
"""
import json
import os
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlsplit

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "run", "oob_state.json")
BASE = os.environ.get("OOB_BASE", "webhook.site")
PROXIES = {"http": "http://127.0.0.1:17891", "https": "http://127.0.0.1:17891"}
ISH_BIN = os.path.join(HERE, "bin", "interactsh-client")
ISH_OUT = os.path.join(HERE, "run", "oob_interactsh.jsonl")
ISH_PAYLOAD = os.path.join(HERE, "run", "oob_interactsh.payload")
ISH_LOG = os.path.join(HERE, "run", "oob_interactsh.log")


def http(method, url, **kw):
    """唯一出站口：失败不兜底不重试，一句中文直接抛。"""
    try:
        r = requests.request(method, url, proxies=PROXIES, timeout=20, **kw)
    except requests.RequestException as e:
        raise SystemExit(f"[oob] 出站失败，先看 0dcloud 代理 17891 是否在线：{e}") from e
    if not r.ok:  # webhook.site 建 bin 是 201，2xx 通吃
        raise SystemExit(f"[oob] {method} {url} HTTP {r.status_code}：{r.text[:120]}")
    return r.json()


def opt(flag, default):
    """手解析 --flag value，缺省给 default。"""
    return sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv else default


def load_state():
    with open(STATE) as f:
        return json.load(f)


def pick_backend():
    if "--backend" in sys.argv:
        return opt("--backend", "interactsh")
    return os.environ.get("OOB_BACKEND", "interactsh")


def ish_alive(rec):
    """pid 存活且 cmdline 确是本工具的 interactsh-client（防 pid 复用误认）。"""
    if "pid" not in rec:
        return False
    try:
        with open(f"/proc/{rec['pid']}/cmdline", "rb") as f:
            return "interactsh-client" in f.read().decode(errors="replace")
    except OSError:
        return False


def ish_start():
    """起常驻 interactsh-client 守护并等出域；成功返回 rec，失败抛 SystemExit。"""
    os.makedirs(os.path.dirname(ISH_OUT), exist_ok=True)
    if os.path.exists(ISH_OUT):  # 旧会话事件轮转，防 poll 混入死域旧数据
        os.replace(ISH_OUT, ISH_OUT + ".prev")
    if os.path.exists(ISH_PAYLOAD):  # 旧域先删，防误读上一会话的域
        os.remove(ISH_PAYLOAD)
    env = {**os.environ, "HTTP_PROXY": PROXIES["http"], "HTTPS_PROXY": PROXIES["https"]}
    with open(ISH_LOG, "ab") as log:
        p = subprocess.Popen(  # start_new_session 脱离本进程组，oob.py 退出守护不陪葬
            [ISH_BIN, "-n", "1", "-json", "-o", ISH_OUT, "-ps", "-psf", ISH_PAYLOAD,
             "-duc", "-pi", "5"],
            stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True, env=env)
    domain = ""
    for _ in range(40):  # 注册+写 payload 文件，最多等 20s
        if p.poll() is not None:
            break
        try:
            with open(ISH_PAYLOAD) as f:
                domain = f.read().strip().splitlines()[0]
        except (OSError, IndexError):
            time.sleep(0.5)
            continue
        if domain:
            return {"pid": p.pid, "domain": domain, "started": time.strftime("%m-%d %H:%M:%S")}
    p.kill()
    tail = ""
    try:
        with open(ISH_LOG, "rb") as f:
            tail = f.read().decode(errors="replace").strip().splitlines()[-1]
    except (OSError, IndexError):
        pass
    raise SystemExit(f"[oob] interactsh 初始化失败（{tail}），细节看 {ISH_LOG}")


def new():
    st = load_state() if os.path.exists(STATE) else {}
    backend = pick_backend()
    url = None
    if backend == "interactsh":
        if not os.path.exists(ISH_BIN):
            print(f"[oob] {ISH_BIN} 不存在，自动降级 webhook.site", file=sys.stderr)
        else:
            rec = st.get("interactsh", {})
            if not ish_alive(rec):
                try:
                    rec = ish_start()
                except SystemExit as e:  # 降级链：interactsh 挂了退 webhook
                    print(f"{e}，自动降级 webhook.site", file=sys.stderr)
                    rec = {}
            if rec:
                st["interactsh"] = rec
                url = f"http://{rec['domain']}"
    if url is None:  # webhook 路径（兜底/显式指定）
        backend = "webhook"
        if "uuid" not in st:  # 复用同一 bin：仅首次建档时 POST /token
            st["uuid"] = http("POST", f"https://{BASE}/token")["uuid"]
        url = f"https://{BASE}/{st['uuid']}"
    tag = opt("--tag", "-")
    st["backend"] = backend
    st.setdefault("history", {}).setdefault(tag, []).append(time.strftime("%m-%d %H:%M:%S"))
    with open(STATE, "w") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    print(url)


def poll():
    if not os.path.exists(STATE):
        raise SystemExit("[oob] run/oob_state.json 无 bin，先 ./oob.py new")
    wait = int(opt("--wait", "0"))
    if wait:
        print(f"[oob] 等 {wait}s 再查……", file=sys.stderr)
        time.sleep(wait)
    st = load_state()
    if st.get("backend", "webhook") == "interactsh":
        hits = ish_hits(st["interactsh"])
    else:
        uuid = st["uuid"]
        # 实测列表端点是 /token/<uuid>/requests（/api/v1/... 那条落到站内翻译 demo 假页）
        hits = http("GET", f"https://{BASE}/token/{uuid}/requests?page=1")["data"]
        hits = [{"t": rq["created_at"], "ip": rq["ip"], "method": rq["method"],
                 "path": rq["url"], "ua": rq["user_agent"], "q": rq["query"]} for rq in hits]
    for h in hits:  # JSON 行输出：脚本/模型逐行 json.loads 即得
        print(json.dumps(h, ensure_ascii=False))
    if not hits:
        print("[oob] 暂无回连", file=sys.stderr)


def ish_hits(rec):
    """读守护落盘的 jsonl，http 事件映射成 webhook 同形记录（dns/smtp 噪声滤掉）。"""
    if not ish_alive(rec):
        print(f"[oob] interactsh 守护(pid={rec.get('pid','?')}) 已退出，仅剩存量事件；"
              f"下次 new 将重启换新域", file=sys.stderr)
    try:
        with open(ISH_OUT) as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    hits = []
    for ln in lines:
        try:  # 守护并发追加，末行可能写一半：坏行跳过不致命
            ev = json.loads(ln)
        except ValueError:
            continue
        if ev.get("protocol") != "http":
            continue
        first, _, rest = ev["raw-request"].partition("\r\n")  # 首个 \r\n\r\n 在串尾，须先切首行
        method, target = first.split(" ")[:2]
        header_blob = rest.partition("\r\n\r\n")[0]
        hh = {k.strip().lower(): v.strip() for k, _, v in
              (h.partition(":") for h in header_blob.split("\r\n"))}
        if not target.startswith("http"):  # origin-form 补成绝对 URL，对齐 webhook 的 url 字段
            target = f"http://{hh.get('host', rec.get('domain', ''))}{target}"
        hits.append({"t": ev["timestamp"], "ip": ev["remote-address"], "method": method,
                     "path": target, "ua": hh.get("user-agent", "-"),
                     "q": {k: v[0] for k, v in parse_qs(urlsplit(target).query).items()}})
    return hits


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("new", "poll"):
        raise SystemExit(__doc__)
    {"new": new, "poll": poll}[sys.argv[1]]()


if __name__ == "__main__":
    main()
