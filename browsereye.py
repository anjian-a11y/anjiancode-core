# -*- coding: utf-8 -*-
"""
browsereye.py — attack agent 的"眼睛"：真浏览器渲染/网络链/交互/JS-challenge 服务（2026-09-23 新建，attack.py 冻结令下独立文件）
================================================================================
架构：常驻 HTTP 服务（127.0.0.1:12401），attack.py 零改动——战场模型把本服务当普通
URL 打即可（http 工具调 http://127.0.0.1:12401/render?url=...）。headless chromium
(playwright) 吃 ~500M 内存 0 显存，与 llama server 不挤。

端点（全部 GET 便于模型零成本调用，POST 版 /act 除外）：
  /render?url=&wait=&full=&timeout=   渲染 → 最终 DOM/可见文本/表单/链接/cookies(Set-Cookie 格式)/storage
  /net?url=&scope=&timeout=           网络请求链全录（XHR/fetch 优先）——SPA 真实 API 面就在这
  /act (POST JSON)                    交互链：goto/click/fill/wait/press/extract 步骤序列
  /solve?url=&timeout=                JS challenge 等待+cookie 收割（TEO 类渲染即过，非 JS 类直接收割现状）
  /rotate                             mihomo API 换出口节点（打靶 IP 轮换）

启动：~/lrn/ai/venv/bin/python browsereye.py   （或 venv/bin/python -m uvicorn 兼容）
依赖：venv 已装 playwright/fastapi/uvicorn；chromium 在 ~/.cache/ms-playwright
代理：默认全部流量走 0dcloud 127.0.0.1:17891（chromium --proxy-server）；nowarp=1 走直连
      ——与 attack.py 的 warp/nowarp 语义对齐；本地靶（127.0.0.1/192.168.*/10.*）自动直连
安全：仅绑 127.0.0.1；URL 拒 file:// （防本地文件读取）；其余内网地址放行（本地靶场是常态目标）
"""
import asyncio, json, re, sys, time, urllib.parse

from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse

from playwright.async_api import async_playwright

PROXY = "http://127.0.0.1:17891"          # 0dcloud 混合端口
MIHOMO = "http://127.0.0.1:9090"          # mihomo API（换出口节点）
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
LOCAL_RE = re.compile(r"^(127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|localhost|\[::1\])")
MAX_HTML = 200_000   # /render 默认 HTML 截断
MAX_TEXT = 50_000    # 可见文本截断

STEALTH_JS = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
Object.defineProperty(navigator, 'languages', {get: () => ['zh-CN','zh','en']});
Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3,4,5]});
window.chrome = window.chrome || {runtime: {}};
"""

app = FastAPI(title="browsereye", docs_url=None, redoc_url=None)
_pw = None; _browser = None; _ctx = None


def _norm_url(u: str) -> str:
    u = (u or "").strip()
    if not u:
        raise ValueError("缺 url")
    if u.startswith("file:") or u.startswith("about:") or u.startswith("data:"):
        raise ValueError("禁 file/about/data 协议")
    if not re.match(r"^https?://", u):
        u = "http://" + u
    return u


def _use_proxy(u: str, force_direct: bool) -> str | None:
    """本地网段或 force_direct → 直连；否则走 0dcloud"""
    if force_direct:
        return None
    host = urllib.parse.urlparse(u).hostname or ""
    if LOCAL_RE.match(host):
        return None
    return PROXY


async def _get_ctx(direct: bool = False):
    """惰性 per-proxy 上下文：proxy 不同则新 context（复用同一 browser）"""
    global _ctx, _ctx_direct
    if _browser is None:
        raise RuntimeError("browser 未启动")
    want_direct = direct
    if _ctx is None or _ctx_direct != want_direct:
        if _ctx is not None:
            try: await _ctx.close()
            except Exception: pass
        _ctx = await _browser.new_context(
            user_agent=UA, viewport={"width": 1366, "height": 900},
            ignore_https_errors=True, java_script_enabled=True,
            proxy={"server": PROXY} if not want_direct else None)
        await _ctx.add_init_script(STEALTH_JS)
        _ctx_direct = want_direct
    return _ctx
_ctx_direct = None


async def _page(url: str, direct: bool = False):
    ctx = await _get_ctx(direct)
    p = await ctx.new_page()
    p.set_default_timeout(15000)
    return p


@app.on_event("startup")
async def _startup():
    global _pw, _browser
    _pw = await async_playwright().start()
    _browser = await _pw.chromium.launch(
        headless=True,
        args=["--disable-blink-features=AutomationControlled", "--no-sandbox",
              "--disable-dev-shm-usage", f"--proxy-server={PROXY}"])
    print(f"[browsereye] chromium up, 外网流量走 {PROXY}", flush=True)


@app.on_event("shutdown")
async def _shutdown():
    for closer in ((_ctx and _ctx.close), (_browser and _browser.close), (_pw and _pw.stop)):
        if closer:
            try: await closer()
            except Exception: pass


def _jar(cookies: list) -> list:
    """playwright cookies → Set-Cookie 兼容行（attack.py 的 jar 直接吃）"""
    out = []
    for c in cookies:
        v = f"{c['name']}={c['value']}; Path={c.get('path','/')}"
        if c.get("domain"): v += f"; Domain={c['domain']}"
        if c.get("expires", -1) > 0: v += f"; Expires={int(c['expires'])}"
        if c.get("secure"): v += "; Secure"
        if c.get("httpOnly"): v += "; HttpOnly"
        out.append(v)
    return out


@app.get("/render")
async def render(url: str, wait: float = 2.5, full: int = 0, timeout: int = 30, nowarp: int = 0):
    try:
        url = _norm_url(url)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    p = await _page(url, direct=bool(nowarp))
    try:
        t0 = time.time()
        resp = await p.goto(url, timeout=timeout * 1000, wait_until="domcontentloaded")
        try: await p.wait_for_load_state("networkidle", timeout=int(wait * 1000))
        except Exception: pass
        html = await p.content()
        text = (await p.inner_text("body")) if await p.query_selector("body") else ""
        forms = await p.evaluate("""() => [...document.querySelectorAll('form')].map(f => ({
            action: f.action, method: (f.method||'get').toUpperCase(),
            fields: [...f.querySelectorAll('input,select,textarea')].map(i =>
                `${i.type}:${i.name||'?'}`)}) )""")
        links = await p.evaluate("""() => [...new Set([...document.querySelectorAll('a[href]')]
            .map(a => a.href))].slice(0, 200)""")
        cookies = await p.context.cookies(url)
        storage = await p.evaluate("""() => ({local: Object.keys(localStorage).slice(0,50),
            session: Object.keys(sessionStorage).slice(0,50)})""")
        return {
            "url_final": p.url, "status": resp.status if resp else None,
            "title": await p.title(), "elapsed": round(time.time() - t0, 1),
            "html": html if full else html[:MAX_HTML],
            "html_truncated": (not full) and len(html) > MAX_HTML,
            "text": text[:MAX_TEXT], "text_len": len(text),
            "forms": forms, "links": links,
            "cookies": _jar(cookies),   # Set-Cookie 兼容数组——灌回 attack.py jar 用
            "storage_keys": storage,
        }
    except Exception as e:
        return {"error": f"{type(e).__name__}: {str(e)[:300]}", "url": url}
    finally:
        await p.close()


@app.get("/net")
async def netlog(url: str, scope: int = 0, timeout: int = 25, nowarp: int = 0):
    """网络请求链全录：SPA 的 XHR/fetch 端点=真实 API 面。scope=1 只留同 host"""
    try:
        url = _norm_url(url)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    reqs: list = []
    p = await _page(url, direct=bool(nowarp))

    def on_req(r):
        try:  # 回调参数即 Request 本身（r.method），非包装对象——首版写 r.request.method 静默 AttributeError 录 0 条
            reqs.append({"m": r.method, "url": r.url, "t": r.resource_type})
        except Exception: pass

    def on_resp(r):
        try:
            for it in reqs:
                if it["url"] == r.request.url and "s" not in it:
                    it["s"] = r.status
        except Exception: pass

    p.on("request", on_req); p.on("response", on_resp)
    try:
        await p.goto(url, timeout=timeout * 1000, wait_until="domcontentloaded")
        try: await p.wait_for_load_state("networkidle", timeout=6000)
        except Exception: pass
        await p.wait_for_timeout(1200)
        host = urllib.parse.urlparse(url).hostname or ""
        items = reqs
        if scope:
            items = [r for r in items if urllib.parse.urlparse(r["url"]).hostname == host]
        api = [r for r in items if r.get("rt") in ("xhr", "fetch")]
        static = [r for r in items if r.get("rt") not in ("xhr", "fetch")]
        return {"url_final": p.url, "total": len(items),
                "api_first": api[:120], "static_sample": static[:60]}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {str(e)[:300]}", "url": url,
                "partial": reqs[:80]}
    finally:
        await p.close()


ACT_OK = {"goto", "click", "fill", "wait", "press", "extract", "check", "eval"}

@app.post("/act")
async def act(spec: dict):
    """交互链：{url, steps:[{type,selector,value,timeout_ms}], return:"text"|"dom"|"cookies"}
    type: goto/click/fill/wait/press/extract/check/eval；任一步失败返回进度+现场不整链崩"""
    url = spec.get("url") or ""
    steps = spec.get("steps") or []
    want = spec.get("return", "text")
    if not steps or not url:
        return JSONResponse({"error": "缺 url 或 steps"}, status_code=400)
    bad = [s.get("type") for s in steps if s.get("type") not in ACT_OK]
    if bad:
        return JSONResponse({"error": f"未知 step 类型: {bad}（可用 {sorted(ACT_OK)}）"}, status_code=400)
    try:
        url = _norm_url(url)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    p = await _page(url, direct=bool(spec.get("nowarp")))
    done: list = []
    try:
        await p.goto(url, timeout=20000)  # spec.url 先落地（首版漏 goto：无 goto 步骤时页面停在 about:blank，fill 全超时）
        for i, s in enumerate(steps):
            t = s.get("type"); sel = s.get("selector"); val = s.get("value")
            ms = int(s.get("timeout_ms", 8000))
            if t == "goto":
                await p.goto(val or url, timeout=ms)
            elif t == "click":
                await p.click(sel, timeout=ms)
            elif t == "fill":
                await p.fill(sel, str(val if val is not None else ""), timeout=ms)
            elif t == "wait":
                await p.wait_for_timeout(int(val or 1000))
            elif t == "press":
                await p.press(sel or "body", val or "Enter", timeout=ms)
            elif t == "check":
                ok_ = await p.is_visible(sel, timeout=ms)
                done.append({"i": i, "type": t, "selector": sel, "visible": ok_})
                continue
            elif t == "extract":
                got = await p.eval_on_selector_all(sel, "els => els.map(e => e.innerText.trim()).slice(0,50)")
                done.append({"i": i, "type": t, "selector": sel, "texts": got})
                continue
            elif t == "eval":
                got = await p.evaluate(val or "location.href")
                done.append({"i": i, "type": t, "result": str(got)[:4000]})
                continue
            done.append({"i": i, "type": t, "ok": True})
        out = {"url_final": p.url, "steps_done": len(done), "log": done}
        if want == "dom":
            out["html"] = (await p.content())[:MAX_HTML]
        elif want == "cookies":
            out["cookies"] = _jar(await p.context.cookies(p.url))
        else:
            body = await p.query_selector("body")
            out["text"] = ((await body.inner_text()) if body else "")[:MAX_TEXT]
            out["title"] = await p.title()
        return out
    except Exception as e:
        return {"error": f"step {len(done)} 后失败: {type(e).__name__}: {str(e)[:250]}",
                "url_final": p.url, "steps_done": len(done), "log": done,
                "partial_text": (await _safe_text(p))[:8000]}
    finally:
        await p.close()


async def _safe_text(p) -> str:
    try:
        b = await p.query_selector("body")
        return (await b.inner_text()) if b else ""
    except Exception:
        return ""


@app.get("/solve")
async def solve(url: str, timeout: int = 30, nowarp: int = 0):
    """JS-challenge：goto 后轮询 cookie 直到出现新 cookie/页面不再变化（TEO/RAKsmart/加速乐
    渲染即过的靠浏览器自己执行 JS；返回 Set-Cookie 兼容数组供 attack.py 灌 jar 直连复打）"""
    try:
        url = _norm_url(url)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    p = await _page(url, direct=bool(nowarp))
    try:
        resp = await p.goto(url, timeout=timeout * 1000, wait_until="domcontentloaded")
        base_cookies = {c["name"] for c in await p.context.cookies(url)}
        deadline = time.time() + timeout
        last_html = ""
        while time.time() < deadline:
            await p.wait_for_timeout(1500)
            cur = await p.content()
            cookies = await p.context.cookies(url)
            names = {c["name"] for c in cookies}
            new = names - base_cookies
            if new or (last_html and cur != last_html and len(cur) > 2000):
                await p.wait_for_timeout(800)  # 最后一跳稳定
                cookies = await p.context.cookies(url)
                return {"solved": True, "new_cookies": sorted(names - base_cookies),
                        "cookies": _jar(cookies), "ua": UA,
                        "url_final": p.url, "title": await p.title(),
                        "hint": "把 cookies 数组逐条塞进 attack.py 会话 jar（http 工具带 Cookie 头），UA 也要对齐"}
            last_html = cur
        cookies = await p.context.cookies(url)
        return {"solved": False, "cookies": _jar(cookies), "title": await p.title(),
                "url_final": p.url, "hint": "timeout 内未见 challenge cookie/页面跳变——可能非 JS 挑战或已直通"}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {str(e)[:300]}", "url": url}
    finally:
        await p.close()


@app.get("/rotate")
async def rotate():
    """mihomo API 换出口节点：返回组名+当前节点（换完 IP 立即生效，无需重启）"""
    import urllib.request
    try:
        with urllib.request.urlopen(f"{MIHOMO}/proxies", timeout=5) as r:
            data = json.loads(r.read().decode())
        groups = {k: v for k, v in data.get("proxies", {}).items() if v.get("type") in ("Selector", "URLTest")}
        out = {}
        for name, g in groups.items():
            cur = g.get("now")
            opts = g.get("all") or []
            if len(opts) > 1 and cur:
                nxt = opts[(opts.index(cur) + 1) % len(opts)]
                req = urllib.request.Request(f"{MIHOMO}/proxies/{urllib.parse.quote(name)}",
                                             data=json.dumps({"name": nxt}).encode(), method="PUT")
                with urllib.request.urlopen(req, timeout=5):
                    pass
                out[name] = f"{cur} → {nxt}"
        return {"rotated": out or "无可换组"}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {str(e)[:200]}", "hint": "mihomo API :9090 不可达？0dcloud 未开时打靶本来就该直连（nowarp=1）"}


@app.get("/health")
async def health():
    return {"ok": True, "browser": _browser is not None, "proxy": PROXY}


if __name__ == "__main__":
    import uvicorn
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 12401
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
