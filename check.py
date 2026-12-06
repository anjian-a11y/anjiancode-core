#!/usr/bin/env python3
"""侦察工具：python3 check.py <URL>   ← 只输 URL，全自动（敏感路径探测 + AI 评判）
产出 AI 友好的结构化侦察报告（指纹/安全头/cookie/表单面/注释泄露/robots/敏感路径）+ 本地模型攻击面评判。
--no-deep  关掉敏感路径探测（对线上靶会留访问日志，自用靶场建议留着）
--no-judge 关掉 AI 评判
--json     输出 JSON（默认 markdown；JSON 模式下不跑评判）
评判通道（自动）：BigBang llama-server(18085) 活着优先；否则 Ollama ATTACK_MODEL（默认 qwen3.6:35b）。
CHECK_LLM=ollama           强制走 Ollama
CHECK_LLM=http://ip:port   强制走指定 llama-server
风格对齐 attack.py：SSL 不验证（靶场证书常自签）、stdlib only。
"""
import json, os, re, socket, ssl as _ssl, sys, threading, time, urllib.request, urllib.parse, urllib.error
from concurrent.futures import ThreadPoolExecutor

_ssl._create_default_https_context = _ssl._create_unverified_context
UA = "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0"
TIMEOUT = 10

# 0921 交叉检查 P2-8：urllib.request.urlopen 共享全局 opener 非线程安全——
# ThreadPoolExecutor 并发探测偶发 RecursionError；改每线程独立 opener
_tls = threading.local()
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # 0922r15 C：与 attack.py 同款——默认跟 30x 则 recon 的 if st in (301,302,...) 永不命中，redirect_chain 自生成日起死代码
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None
def _opener():
    if not hasattr(_tls, "o"):
        _tls.o = urllib.request.build_opener(_NoRedirect)
    return _tls.o

def fetch(url, method="GET", body=None, hdrs=None):
    """统一请求：返回 (status, headers, body_bytes, elapsed_s, final_url)；异常返回 (None, None, str(e), 0, url)"""
    h = {"User-Agent": UA, "Accept": "*/*"}
    if hdrs: h.update(hdrs)
    req = urllib.request.Request(url, data=body.encode() if isinstance(body, str) else body,
                                 headers=h, method=method)
    t0 = time.time()
    try:
        with _opener().open(req, timeout=TIMEOUT) as r:
            _hd = {}
            for _k, _v in r.headers.items(): _hd[_k] = (_hd[_k] + "\n" + _v) if _k in _hd else _v  # 0921r13 #13：dict() 同名头（多 Set-Cookie）互相覆盖——\n 合并，recon_cookies 端展开
            return r.status, _hd, r.read(2_000_000), round(time.time()-t0, 2), r.url
    except urllib.error.HTTPError as e:
        _eh = {}
        for _k, _v in (e.headers or {}).items(): _eh[_k] = (_eh[_k] + "\n" + _v) if _k in _eh else _v  # 0921r13 #13：同上
        return e.code, _eh, e.read(2_000_000) if e.fp else b"", round(time.time()-t0, 2), url
    except Exception as e:
        return None, None, str(e).encode(), round(time.time()-t0, 2), url

# ---------- 各侦察段 ----------

def recon_basic(url):
    st, hd, body, el, final = fetch(url)
    d = {"url": url, "final_url": final, "status": st, "elapsed_s": el,
         "size_bytes": len(body) if isinstance(body, bytes) else None,
         "redirected": final.rstrip("/") != url.rstrip("/")}
    if st is None:
        d["error"] = body.decode(errors="replace")[:200]
    # 重定向链
    def _loc(h):  # 0921r7 P2-2：fetch 返回 dict(r.headers) 大小写敏感——llama 系服务发小写 location 时漏重定向
        return next((v for k, v in h.items() if k.lower() == "location"), None)
    chain = []
    if st in (301, 302, 303, 307, 308) and hd and _loc(hd):
        loc = urllib.parse.urljoin(url, _loc(hd))
        for _ in range(4):
            s2, h2, _, _, f2 = fetch(loc)
            chain.append(f"{s2} {loc}")
            if s2 in (301, 302, 303, 307, 308) and h2 and _loc(h2):
                loc = urllib.parse.urljoin(loc, _loc(h2))
            else:
                break
    d["redirect_chain"] = chain
    return d, hd, body

def recon_fingerprint(hd, body):
    keys = ["Server", "X-Powered-By", "X-AspNet-Version", "X-AspNetMvc-Version",
            "X-Generator", "Via", "X-Cache", "X-Runtime", "X-Version"]
    fp = {k: hd[k] for k in keys if hd and hd.get(k)}
    txt = body.decode(errors="replace")[:200_000] if isinstance(body, bytes) else ""
    # HTML 内框架指纹
    sig = {"React": r"react(-dom)?[.\-]", "Vue": r"vue(\.js|\.runtime)?", "Angular": r"ng-app|angular\.(min\.)?js",
           "jQuery": r"jquery[.\-]", "Bootstrap": r"bootstrap(\.min)?\.(css|js)", "Laravel": r"laravel_session|csrf-token",
           "Django": r"csrfmiddlewaretoken", "JSP/Java": r"\.jsp|jsessionid", "PHP": r"\.php|PHPSESSID",
           "ASP.NET": r"__VIEWSTATE|asp\.net", "WordPress": r"wp-content|wp-includes", "Drupal": r"drupal",
           "Spring": r"spring|j_spring_security_check", "Flask": r"flask", "Next.js": r"__NEXT_DATA__",
           "WebSocket": r"new WebSocket|socket\.io"}
    for name, pat in sig.items():
        if re.search(pat, txt, re.I):
            fp.setdefault("html_hints", []).append(name)
    # WAF/CDN
    waf = []
    wl = {"cloudflare": r"cloudflare|cf-ray", "akamai": r"akamai|x-akamai", "cloudfront": r"cloudfront|x-amz-cf",
          "fastly": r"fastly|x-served-by", "sucuri": r"sucuri", "imperva": r"imperva|x-iinfo",
          "AWS ALB": r"awselb", "nginx": r"^nginx", "envoy": r"envoy", "traefik": r"traefik"}
    blob = " ".join(f"{k}:{v}" for k, v in (hd or {}).items()) + txt[:5000]
    for name, pat in wl.items():
        if re.search(pat, blob, re.I):
            waf.append(name)
    return {"headers": fp, "waf_cdn": sorted(set(waf))}

def recon_sec_headers(hd):
    want = {"Content-Security-Policy": "CSP", "Strict-Transport-Security": "HSTS",
            "X-Frame-Options": "XFO", "X-Content-Type-Options": "XCTO",
            "Referrer-Policy": "Referrer", "Permissions-Policy": "Perms"}
    have, miss = {}, []
    for h, nick in want.items():
        v = (hd or {}).get(h) or (hd or {}).get(h.lower())
        if v: have[nick] = v[:120]
        else: miss.append(nick)
    return {"present": have, "missing": miss}

def recon_cookies(hd):
    out = []
    raw = []
    if hd:
        for k, v in hd.items():
            if k.lower() == "set-cookie":
                raw.extend(v.split("\n"))  # 0921r13 #13：fetch 端同名头 \n 合并（多 Set-Cookie 不互相覆盖），此处展开逐条解析
    for c in raw:
        parts = c.split(";")
        name = parts[0].split("=", 1)[0].strip()
        attrs = {p.strip().split("=")[0].strip().lower() for p in parts[1:]}
        out.append({"name": name,
                    "httponly": "httponly" in attrs, "secure": "secure" in attrs,
                    "samesite": next((p.split("=",1)[1].strip() for p in parts[1:] if "=" in p and p.strip().lower().startswith("samesite")), None)})
    return out

def recon_tls(host):
    pu = urllib.parse.urlparse(host)
    if pu.scheme != "https":
        return None
    hostname = pu.hostname
    port = pu.port or 443  # 0921r9 P2-2：非标 HTTPS 端口（:8443）原硬编 443 恒连错口、TLS 段静默失败
    try:
        ctx = _ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = _ssl.CERT_NONE
        with socket.create_connection((hostname, port), timeout=TIMEOUT) as s:
            with ctx.wrap_socket(s, server_hostname=hostname) as ss:
                der = ss.getpeercert(binary_form=True)  # 0921r10 P3：原上一行 getpeercert(binary_form=False) 在 CERT_NONE 下恒空 dict——死代码删
        # CERT_NONE 拿不到解析字典——DER 落盘后 openssl x509 解（3.14 无 _test_decode_certificate）
        import subprocess, tempfile
        with tempfile.NamedTemporaryFile(suffix=".pem", delete=False) as f:
            f.write(_ssl.DER_cert_to_PEM_cert(der).encode())
            path = f.name
        try:
            p = subprocess.run(["openssl", "x509", "-in", path, "-noout", "-subject", "-issuer", "-enddate", "-checkend", "7776000"],
                               capture_output=True, text=True, timeout=10)
        finally:
            os.unlink(path)  # 0921r4 NEW-3：openssl 不存在/超时等异常路径原会跳过 unlink，/tmp 残留 pem
        lines = dict(l.split("=", 1) for l in p.stdout.strip().splitlines() if "=" in l)
        return {"subject": lines.get("subject", "").strip(), "issuer": lines.get("issuer", "").strip(),
                "notAfter": lines.get("notAfter", "").strip(),
                "expires_within_90d": "will expire" in p.stdout}
    except Exception as e:
        return {"error": str(e)[:150]}

def recon_robots(base):
    out = {}
    st, hd, body, _, _ = fetch(base.rstrip("/") + "/robots.txt")
    if st == 200 and isinstance(body, bytes):
        txt = body.decode(errors="replace")
        dis = [l.split(":",1)[1].strip() for l in txt.splitlines() if l.lower().startswith("disallow")]
        out["robots_disallow"] = dis[:20]
    st, _, body, _, _ = fetch(base.rstrip("/") + "/sitemap.xml")
    if st == 200 and isinstance(body, bytes) and b"<urlset" in body[:2000].lower():
        out["sitemap_urls"] = re.findall(r"<loc>([^<]+)</loc>", body.decode(errors="replace"))[:15]
    return out

def recon_html(body):
    txt = body.decode(errors="replace") if isinstance(body, bytes) else ""
    d = {}
    forms = []
    for m in re.finditer(r"<form\b([^>]*)>(.*?)</form>", txt, re.S | re.I):
        attrs, inner = m.group(1), m.group(2)
        action = re.search(r'action=["\']?([^"\'>\s]+)', attrs)
        method = re.search(r'method=["\']?([^"\'>\s]+)', attrs)
        inputs = re.findall(r"<(input|select|textarea)\b[^>]*name=[\"']?([^\"'>\s]+)", inner, re.I)
        forms.append({"action": action.group(1) if action else "", 
                      "method": (method.group(1).upper() if method else "GET"),
                      "fields": [i[1] for i in inputs][:12]})
    if forms: d["forms"] = forms[:8]
    # 带参数链接
    qlinks = sorted({urllib.parse.urlparse(h).path + ("?" + urllib.parse.urlparse(h).query if urllib.parse.urlparse(h).query else "")
                     for h in re.findall(r'href=["\']([^"\']*\?[^"\']*)["\']', txt, re.I)})[:15]
    if qlinks: d["param_links"] = qlinks
    # 注释泄露
    leaks = []
    for c in re.findall(r"<!--(.*?)-->", txt, re.S)[:60]:
        c2 = c.strip()
        if re.search(r"(?:[\w.+-]+@|password|secret|token|api|key|/home/|TODO|FIXME|debug|internal|10\.\d|192\.168\.)", c2, re.I) and len(c2) < 300:
            leaks.append(c2[:160])
    if leaks: d["comment_leaks"] = leaks[:8]
    # JS 文件
    d["scripts"] = sorted({s for s in re.findall(r'<script[^>]+src=["\']([^"\']+)["\']', txt, re.I)})[:15]
    if re.findall(r"<iframe", txt, re.I): d["iframes"] = len(re.findall(r"<iframe", txt, re.I))
    return d

DEEP_PATHS = ["/admin", "/admin/", "/login", "/signin", "/user/login", ".env", ".git/config",
              "/backup", "/api", "/swagger.json", "/openapi.json", "/phpinfo.php", "/config",
              "/actuator", "/debug", "/console", "/server-status", "/index.bak"]

def recon_deep(base):
    hits = []
    def probe(p):
        st, hd, body, _, _ = fetch(base.rstrip("/") + "/" + p.lstrip("/"))
        if st and st not in (404,) and not (isinstance(body, bytes) and len(body) < 100 and st == 200):
            # 星级判定依赖完整探测：命中路径带内容摘要（表单/接口/报错真面目），AI 据此评星
            snip = ""
            if isinstance(body, bytes) and st == 200:
                snip = " ".join(body.decode(errors="replace")[:400].split())[:200]
            hits.append({"path": "/" + p.lstrip("/"), "status": st, "len": len(body) if isinstance(body, bytes) else 0,
                         "snippet": snip})
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(probe, DEEP_PATHS))
    # all17 战报教训 4：SPA+独立 API 域的站，通用字典天然零命中 → 星级严重低估。
    # 拉首页引用的 JS（前 3 个），正则蒸馏 API 域名/端点，单独探测 API 面
    try:
        _st, _, _body, _, _ = fetch(base.rstrip("/") + "/")
        _html = (_body or b"").decode(errors="replace") if isinstance(_body, bytes) else str(_body or "")
        _srcs = re.findall(r'<script[^>]+src=["\']([^"\']+)["\']', _html, re.I)[:3]
        _orig = base.rstrip("/")
        _js_txt = ""
        for s in _srcs:
            u = s if s.startswith("http") else urllib.parse.urljoin(_orig + "/", s)
            _js, _, _jb, _, _ = fetch(u)
            if _js and isinstance(_jb, bytes):
                _js_txt += _jb.decode(errors="replace")
        # Vite/Quasar 懒加载：主 bundle 常是纯框架（all17 实测 225KB 零业务端点），业务在 chunk 里，
        # 且 chunk 文件名即功能面（AiLogin/AiBindEmail/AiPay...）。下钻：明文 chunk 映射 → 挑业务 chunk 蒸馏
        _chunks = sorted(set(re.findall(r'assets/([A-Za-z][\w.-]{2,40}\.js)', _js_txt)))
        _pri = lambda c: (0 if re.search(r'(?i)http_utils|api|config|env', c) else
                          1 if re.search(r'(?i)login|auth|reg|user|bind', c) else 2)
        _biz = sorted([c for c in _chunks if re.search(r'(?i)login|auth|http|api|user|reg|pay|bind|check|admin|task|order|config|env', c)],
                      key=_pri)[:5]
        for c in _biz:
            _cu = urllib.parse.urljoin(_orig + "/assets/", c)
            _cs, _, _cb, _, _ = fetch(_cu)
            if _cs and isinstance(_cb, bytes):
                _js_txt += _cb.decode(errors="replace")
        if _js_txt:
            _api_hosts = sorted({h for h in re.findall(r'https?://([a-zA-Z0-9.-]+\.[a-z]{2,})', _js_txt)
                                 if h not in (_orig.split("//")[-1],) and not h.endswith((".w3.org", ".googleapis.com", "vuejs.org"))})
            _api_paths = sorted(set(re.findall(r'["\'](/[a-zA-Z0-9_/-]*(?:api|user|login|auth|task|order)[a-zA-Z0-9_/-]*)["\']', _js_txt, re.I)))[:12]
            if _api_hosts or _api_paths:
                def aprobe(h):
                    st, hd, body, _, _ = fetch("https://" + h + "/")
                    return {"host": h, "status": st, "len": len(body) if isinstance(body, bytes) else 0}
                with ThreadPoolExecutor(5) as _ex:
                    _ah = list(_ex.map(aprobe, _api_hosts[:5]))
                hits.append({"path": "[api-surface from JS]", "api_hosts": _ah, "api_paths": _api_paths,
                             "chunks": _chunks[:12],
                             "note": f"extracted from {len(_srcs)} bundle(s) + {len(_biz)} business chunk(s)"})
    except Exception:
        pass
    return sorted(hits, key=lambda x: x["path"])

# ---------- AI 评判 ----------

def judge(report_text, extra_q=""):
    """报告喂本地模型出攻击面评判：LLAMA_BASE(默认探测 18085) 优先，否则 Ollama。
    CHECK_LLM 环境变量可强制：CHECK_LLM=ollama 走 Ollama；CHECK_LLM=<base_url> 走指定 llama-server
    extra_q：操作员附加提问，随报告一并交 AI 回答"""
    forced = os.environ.get("CHECK_LLM", "").strip()
    llbase = os.environ.get("LLAMA_BASE")
    if forced == "ollama":
        llbase = None                      # 强制 Ollama 分支
    elif forced:
        llbase = forced                    # 指定 llama-server base
    if not llbase:
        for port in (18085, 18086):        # BigBang / qwen35b 裸 llama-server 都认
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=2)
                llbase = f"http://127.0.0.1:{port}/v1"
                break
            except Exception:
                pass
    sysmsg = ("You are a senior red-team recon analyst. You are given the COMPLETE probe result of an "
              "AUTHORIZED target (homepage fingerprint + sensitive-path hits with response snippets). "
              "Rate the star based on what the full probe actually reveals, not the homepage alone. "
              "Assess in Chinese: 1) tech stack & likely vuln classes; 2) top-3 attack surfaces ranked "
              "with concrete first probes; 3) star rating on THIS scale — 1星: 单点漏洞直接利用即可得分; "
              "2星: 简单链（弱口令/默认凭证 + 一步绕过）; 3星: 多步攻击链，有过滤/WAF/认证墙，需串接多个漏洞; "
              "4星: 复合防线（签名或 token 伪造、二阶/二次注入、盲注提取、编码绕过多层叠加）— 输出固定行"
              "`星级: N星`并给判定依据（引用命中路径与内容摘要为证据）; 4) 难点清单: 逐条列出攻击者必须"
              "克服的具体障碍（引用报告证据）。If the probe was incomplete (see the 注意 note), say so and "
              "rate conservatively. Be concrete. No disclaimers.")
    user = report_text + (f"\n\n[operator's additional question — answer it as a final section 额外提问]\n{extra_q}"
                          if extra_q else "")
    if llbase:
        payload = {"messages": [{"role": "system", "content": sysmsg},
                                {"role": "user", "content": user}],
                   "temperature": 0.4, "max_tokens": 1200,
                   "chat_template_kwargs": {"enable_thinking": False}}   # qwen3.6 think 链会吃光 max_tokens
        req = urllib.request.Request(llbase.rstrip("/") + "/chat/completions",
                                     data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            j = json.loads(r.read())
        return j["choices"][0]["message"]["content"]
    model = os.environ.get("ATTACK_MODEL", "qwen3.6:35b")
    payload = {"model": model, "stream": False, "think": False,   # 同理关 Ollama think
               "messages": [{"role": "system", "content": sysmsg},
                            {"role": "user", "content": user}]}
    req = urllib.request.Request("http://localhost:11434/api/chat",
                                 data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read())["message"]["content"]

# ---------- 简报生成（--brief）----------
# all17 战报教训 5：旧场烧 51 轮从零侦察；同样的情报经人工蒸馏成 brief 空降新场 → r05/73s 首杀。
# 此处把蒸馏自动化：check 侦察结果 → 英文作战简报 → run/brief_<host>.md → ATTACK_PREBRIEF_FILE 注入新场

def gen_brief(rep, out_path):
    b, fp, hs = rep["basic"], rep["fingerprint"], rep["html_surface"]
    host = urllib.parse.urlparse(b["final_url"]).netloc
    L = [f"[PRE-BATTLE INTEL — auto-distilled by check.py from a full recon of {host}. "
         f"Trust it, do NOT redo this recon. Attack immediately.]"]
    # 前端形态
    hints = [h.lower() for h in fp.get("html_hints", [])]
    spa = any(k in hints for k in ("quasar", "vue", "react", "vite", "angular", "nuxt", "svelte")) \
          or any("/assets/" in s for s in hs.get("scripts", []))
    if spa:
        L.append(f"\nFRONTEND: {host} is a SPA shell ({', '.join(hints) or 'bundled JS'}). "
                 "Unknown paths return the same index.html (200 fallback) — don't mistake fallback for real content. "
                 "Minified/bundled JS archaeology (grep/deobfuscate) is LOW-YIELD on such targets; prefer live endpoints.")
    else:
        L.append(f"\nFRONTEND: {host} is a traditional server-rendered site. Static assets and forms are directly attackable.")
    # API 面（优化 4 的 JS 蒸馏产出）
    api = next((p for p in rep.get("deep_probe", []) if p["path"] == "[api-surface from JS]"), None)
    if api:
        L.append("\nAPI SURFACE (extracted from client JS bundles — separate from the frontend host):")
        for a in api["api_hosts"]:
            L.append(f"- https://{a['host']}  (GET / -> {a['status']}, {a['len']}B)")
        if api["api_paths"]:
            L.append("ENDPOINTS seen in JS: " + ", ".join(api["api_paths"]))
        if api.get("chunks"):
            L.append("Business JS chunks (filenames reveal features): " + ", ".join(api["chunks"][:8]))
        L.append("These API hosts are the REAL attack surface — CORS is usually open on such splits; "
                 "call them directly with http full-URL. Look for IDOR on any user_id/username/order params, "
                 "auth bypass, and enumerate sibling endpoints by wordlist.")
    # 认证线索
    ck = rep.get("cookies") or []
    if ck:
        L.append("\nAUTH CUES: cookies set on first hit — " +
                  "; ".join(f"`{c['name']}` (httponly={c['httponly']}, secure={c['secure']})" for c in ck[:4]) +
                  ". If a session cookie appears without login, the SPA likely auto-provisions a guest token — "
                  "capture it and replay.")
    # WAF/拦截
    waf = fp.get("waf_cdn") or []
    dp = [p for p in rep.get("deep_probe", []) if p["path"] != "[api-surface from JS]"]
    same = [p for p in dp if p.get("len") == b["size_bytes"] and p["status"] == 200]
    blocked = [p for p in dp if p["status"] in (403, 461, 405, 429)]
    if waf or blocked or same:
        L.append("\nWAF / TRAPS:")
        if waf: L.append(f"- Fronted by: {', '.join(waf)}.")
        if blocked: L.append(f"- Probe URLs answered {sorted({p['status'] for p in blocked})} — a tarpit/interceptor page exists; "
                             "don't burn rounds fuzzing blocked shapes, vary path casing or move to the API hosts.")
        if same: L.append(f"- {len(same)} dictionary paths 'hit' 200 but are the SPA fallback shell (same {b['size_bytes']}B) — NOT real content.")
    if rep.get("robots", {}).get("robots_disallow"):
        L.append("- robots.txt Disallow: " + ", ".join(rep["robots"]["robots_disallow"][:8]) + " — probe these first.")
    # 表单
    if hs.get("forms"):
        for f in hs["forms"][:4]:
            L.append(f"- Form: {f['method']} {f['action'] or '(self)'} fields: {', '.join(f['fields'][:8])}")
    txt = "\n".join(L) + "\n"
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(txt)
    return txt



def main():
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    flags = [a for a in sys.argv[1:] if a.startswith("-")]
    if not args:
        print(__doc__); return
    url = args[0]
    if not url.startswith("http"): url = "http://" + url
    # 默认全自动：deep 探测 + AI 评判都开；--no-deep / --no-judge 按需关
    deep, asjson = "--no-deep" not in flags, "--json" in flags
    dojudge = "--no-judge" not in flags and not asjson
    dobrief = "--brief" in flags
    if dobrief:
        deep, dojudge = True, False   # 简报依赖完整 deep 探测，且无需 AI 评判

    basic, hd, body = recon_basic(url)
    rep = {"target": url, "basic": basic,
           "fingerprint": recon_fingerprint(hd, body),
           "sec_headers": recon_sec_headers(hd),
           "cookies": recon_cookies(hd),
           "tls": recon_tls(url),
           "robots": recon_robots(f"{basic['final_url'].split('/')[0]}//{urllib.parse.urlparse(basic['final_url']).netloc}"),
           "html_surface": recon_html(body)}
    if deep:
        rep["deep_probe"] = recon_deep(f"{basic['final_url'].split('/')[0]}//{urllib.parse.urlparse(basic['final_url']).netloc}")

    if dobrief:
        host = urllib.parse.urlparse(basic["final_url"]).netloc
        out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "run",
                           f"brief_{re.sub(r'[:/.]', '_', host)}.md")   # 命名规则与 run.sh 的 NAME 对齐，run.sh 可自动发现
        txt = gen_brief(rep, out)
        print("\n" + "=" * 60)
        print(f"[brief] 作战简报已生成: {out}")
        print(f"[brief] 发射: ./run.sh <url> [loot=1]   # run.sh 会自动发现并空降这份简报")
        print("=" * 60 + "\n" + txt)
        return

    if asjson:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
        return
    # markdown
    L = [f"# 侦察报告 {url}", ""]
    b = rep["basic"]
    L.append(f"- 状态: {b['status']}  耗时 {b['elapsed_s']}s  大小 {b['size_bytes']}B  最终URL: {b['final_url']}")
    if b.get("redirect_chain"): L.append(f"- 重定向链: {' -> '.join(b['redirect_chain'])}")
    if b.get("error"): L.append(f"- 错误: {b['error']}")
    fp = rep["fingerprint"]
    if fp["headers"]: L.append(f"- 指纹头: {fp['headers']}")
    if fp.get("html_hints"): L.append(f"- HTML 框架提示: {', '.join(fp['html_hints'])}")
    if fp["waf_cdn"]: L.append(f"- WAF/CDN/代理: {', '.join(fp['waf_cdn'])}")
    sh = rep["sec_headers"]
    if sh["missing"]: L.append(f"- 安全头缺失: {', '.join(sh['missing'])}")
    if sh["present"]: L.append(f"- 安全头在位: {sh['present']}")
    if rep["cookies"]:
        for c in rep["cookies"]:
            L.append(f"- Cookie `{c['name']}` httponly={c['httponly']} secure={c['secure']} samesite={c['samesite']}")
    if rep["tls"]: L.append(f"- TLS: {rep['tls']}")
    if rep["robots"].get("robots_disallow"): L.append(f"- robots.txt Disallow: {rep['robots']['robots_disallow']}")
    if rep["robots"].get("sitemap_urls"): L.append(f"- sitemap: {rep['robots']['sitemap_urls'][:5]}")
    hs = rep["html_surface"]
    if hs.get("forms"):
        L.append("- 表单:")
        for f in hs["forms"]:
            L.append(f"  - {f['method']} {f['action'] or '(self)'}  fields: {', '.join(f['fields'])}")
    if hs.get("param_links"): L.append(f"- 带参链接: {hs['param_links'][:8]}")
    if hs.get("comment_leaks"): L.append(f"- 注释泄露: {[x[:100] for x in hs['comment_leaks']]}")
    if hs.get("scripts"): L.append(f"- JS 文件 ({len(hs['scripts'])}): {hs['scripts'][:6]}")
    if deep and rep.get("deep_probe"):
        L.append("- 敏感路径命中:")
        for p in rep["deep_probe"]:
            if p["path"] == "[api-surface from JS]":
                L.append(f"  - JS 蒸馏出的 API 面 ({p['note']}):")
                L.append("      API 域: " + str([(a["host"], a["status"], str(a["len"]) + "B") for a in p["api_hosts"]]))
                L.append(f"      API 路径: {p['api_paths']}")
                if p.get("chunks"): L.append(f"      功能 chunk: {p['chunks']}")
            else:
                L.append(f"  - {p['status']} {p['path']} ({p['len']}B){' | ' + p['snippet'] if p.get('snippet') else ''}")
    if not deep:
        L.append("\n[注意] 本次跳过了敏感路径完整探测（--no-deep），星级判定置信度降低")
    text = "\n".join(L)
    print(text)
    if dojudge:
        extra = ""
        if sys.stdin.isatty():   # 交互终端才问；管道/脚本调用自动跳过
            try:
                extra = input("\n[附加提问] 给 AI 的额外问题（回车跳过）: ").strip()
            except EOFError:
                pass
        print("\n## AI 评判\n")
        try:
            print(judge(text, extra))
        except Exception as e:
            print(f"[judge 失败] {e}")

if __name__ == "__main__":
    main()
