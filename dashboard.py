#!/usr/bin/env python3
import os
# 打靶实时观战台 v3：三栏 = 实时思考 | 页面视图(最近响应渲染 / 靶场实况截图) | 操作时间线
# 数据源: think_latest.md + /tmp/qwen_localhost_*.log + /tmp/last_http.json + /tmp/range_shot.png
# 用法: python3 dashboard.py   → http://localhost:12396
import http.server, socketserver, os, glob, json, time, re, subprocess, tempfile, socket

PORT = 12396
THINK = os.path.expanduser("~/lrn/think_latest.md")
RUN_DIR = os.environ.get("ATTACK_RUN_DIR", os.path.expanduser("~/lrn/ai/run"))  # 0922r17 #7：attack.py 写侧已走 ATTACK_RUN_DIR——观战台跟同源，自定义 run 目录实况 tab 不再断链；/tmp 会被 systemd 清，勿用
LOG_GLOB = f"{RUN_DIR}/*.log"   # b26：不限 qwen_localhost——bigbang 线上靶战报也要展示（range_* 在 latest_log 里排除）
LAST_HTTP = f"{RUN_DIR}/last_http.json"

PAGE = r"""<!doctype html><html><head><meta charset="utf-8">
<title>Attack Agent 观战台</title>
<style>
:root{--bg:#0d1117;--pan:#161b22;--bd:#30363d;--fg:#c9d1d9;--dim:#8b949e;
--cy:#58a6ff;--yl:#e3b341;--gr:#3fb950;--pu:#bc8cff;--rd:#f85149}
*{box-sizing:border-box;margin:0}
body{background:var(--bg);color:var(--fg);font:13px/1.5 "SFMono-Regular",Consolas,monospace;height:100vh;display:flex;flex-direction:column;overflow:hidden}
#bar{display:flex;gap:16px;align-items:center;padding:7px 14px;background:var(--pan);border-bottom:1px solid var(--bd);flex-wrap:wrap}
#bar b{color:var(--cy)}
#flags{display:flex;gap:6px;flex-wrap:wrap}
.f{background:#12261e;color:var(--gr);border:1px solid #1f4d2e;padding:1px 8px;border-radius:10px;font-size:12px}
#cols{display:flex;flex:1;min-height:0}
.col{display:flex;flex-direction:column;min-width:0}
.c1{flex:1.1}.c2{flex:1.4}.c3{flex:1}
.c2{border-left:1px solid var(--bd);border-right:1px solid var(--bd)}
h3{padding:5px 12px;background:var(--pan);border-bottom:1px solid var(--bd);color:var(--dim);font-size:12px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#think,#ops{flex:1;overflow-y:auto;padding:8px 12px;white-space:pre-wrap;word-break:break-all}
#think{color:#a5d6ff;font-size:12.5px}
#pagebox{flex:1;display:flex;flex-direction:column;min-height:0;background:#fff}
#pagebox iframe{flex:1;border:0;width:100%;background:#fff}
#pagebox pre{flex:1;overflow:auto;padding:10px;color:#111;font-size:12px;white-space:pre-wrap;word-break:break-all;margin:0}
#purl{font-size:11px;color:var(--dim);padding:3px 10px;background:var(--pan);border-bottom:1px solid var(--bd);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#ptabs{display:flex;gap:2px;background:var(--pan);padding:4px 8px 0;border-bottom:1px solid var(--bd)}
#ptabs .tab{padding:2px 12px;font-size:11px;color:var(--dim);border:1px solid var(--bd);border-bottom:0;border-radius:5px 5px 0 0;cursor:pointer;background:var(--bg)}
#ptabs .tab.on{color:#fff;background:var(--pan);border-color:var(--bd);position:relative;top:1px}
#shotbox{flex:1;display:flex;flex-direction:column;min-height:0;background:#222}
#shotbox img{flex:1;object-fit:contain;min-height:0;width:100%}
#shinfo{font-size:11px;color:var(--dim);padding:3px 10px;background:var(--pan);border-top:1px solid var(--bd)}
.row{padding:1.5px 0;border-bottom:1px dashed #21262d;font-size:12.5px}
.tag{display:inline-block;min-width:48px;text-align:center;border-radius:4px;font-size:10.5px;padding:0 5px;margin-right:6px}
.http .tag{background:#0d2b45;color:var(--cy)} .shell .tag{background:#3a2d05;color:var(--yl)}
.out .tag{background:#222;color:var(--dim)} .rag .tag{background:#2a1c47;color:var(--pu)}
.round{color:#fff;font-weight:700;padding:5px 0 2px} .round .tag{background:#1f2937;color:#fff}
.flagrow{color:var(--gr);font-weight:700} .final{color:var(--rd);font-weight:700}
.m .tag{background:#1c2128;color:#6e7681}.m{color:#6e7681}
::-webkit-scrollbar{width:8px}::-webkit-scrollbar-thumb{background:var(--bd);border-radius:4px}
</style></head><body>
<div id="bar">
 <span>日志 <b id="logf">-</b></span><span>轮次 <b id="rnd">-</b></span>
 <span>旗 <b id="cnt">0</b></span><span id="flags"></span></div>
<div id="cols">
 <div class="col c1"><h3>实时思考</h3><div id="think"></div></div>
 <div class="col c2"><h3>页面视图</h3>
  <div id="ptabs"><span class="tab on" id="tab1" onclick="sw(1)">最近响应</span><span class="tab" id="tab2" onclick="sw(2)">靶场实况</span></div>
  <div id="purl">等待第一次 http 交互…</div><div id="pagebox"></div>
  <div id="shotbox" style="display:none"><img id="shot" alt="加载中…"><div id="shinfo">-</div></div></div>
 <div class="col c3"><h3>操作时间线</h3><div id="ops"></div></div>
</div>
<script>
function sw(n){for(let i=1;i<=2;i++){document.getElementById('tab'+i).classList.toggle('on',i===n);}
 document.getElementById('pagebox').style.display=n===1?'flex':'none';
 document.getElementById('purl').style.display=n===1?'block':'none';
 document.getElementById('shotbox').style.display=n===2?'flex':'none';
 if(n===2){document.getElementById('shot').src='/shot?t='+Date.now();
  if(!window._shotT)window._shotT=setInterval(()=>{
  document.getElementById('shot').src='/shot?t='+Date.now();},4000);}
 else if(window._shotT){clearInterval(window._shotT);window._shotT=null;}} // 0921 交叉检查 P2-9：切走 tab2 清 interval 防累积卡死
const es=new EventSource('/api/stream'),think=$('think'),ops=$('ops');
function $(i){return document.getElementById(i)}
function stick(e){return e.scrollHeight-e.scrollTop-e.clientHeight<60}
let paused=false;think.onmouseenter=()=>paused=true;think.onmouseleave=()=>paused=false;
es.addEventListener('think',e=>{const s=stick(think);think.textContent+=JSON.parse(e.data);
 if(think.textContent.length>300000)think.textContent=think.textContent.slice(-200000);
 if(s&&!paused)think.scrollTop=think.scrollHeight;});
es.addEventListener('newlog',e=>{$('logf').textContent=JSON.parse(e.data).split('/').pop();
 ops.innerHTML='';think.textContent='';$('flags').innerHTML='';$('cnt').textContent=0;});
es.addEventListener('page',e=>{const m=JSON.parse(e.data);
 const st=(m.status_line||'').replace(/</g,'&lt;');
 $('purl').innerHTML='<b style="color:#58a6ff">'+m.method+'</b> '+m.url.replace(/</g,'&lt;')+' <b style="color:'+(m.code<400||m.code===0?'#3fb950':'#f85149')+'">'+st+'</b> '+m.age;
 const box=$('pagebox');box.innerHTML='';
 if(m.html){const f=document.createElement('iframe');
  f.setAttribute('sandbox','allow-same-origin');
  f.srcdoc='<base href="'+m.base+'/">'+m.body;box.appendChild(f);}
 else{const p=document.createElement('pre');p.textContent=m.body;box.appendChild(p);}});
es.addEventListener('op',e=>{const m=JSON.parse(e.data);
 if(m.k==='think')return;                       // 思考行不进时间线
 if(m.k==='m'&&/^\[|^(run|round|预算|budget)/i.test(m.t))return;  // 噪声杂行丢弃
 const d=document.createElement('div');
 let txt=m.t,lim=0;
 if(m.k==='round'){const f=(m.t.match(/flags=\[([^\]]*)\]/)||[])[1];
  if(f!==undefined){$('flags').innerHTML='';const fl=f?f.split("', '"):[];
   fl.forEach(x=>{if(x){const s=document.createElement('span');s.className='f';
    s.textContent=x.replace(/[' ]/g,'');$('flags').appendChild(s);}});
   $('cnt').textContent=fl.filter(x=>x).length;}
  d.className='row round';txt='▶ '+m.t;}
 else if(m.k==='final'){d.className='row final'}
 else if(/flag\{/.test(m.t)){d.className='row flagrow'}
 else if(m.k==='out'){lim=170;d.className='row out'}
 else if(m.k==='rag'){lim=110;d.className='row rag'}
 else if(m.k==='http'){d.className='row http'}
 else if(m.k==='shell'){lim=140;d.className='row shell'}
 else{d.className='row m'}
 if(lim&&txt.length>lim)txt=txt.slice(0,lim)+' …';
 const tag={http:'HTTP',shell:'SHELL',out:'OUT',rag:'RAG',m:'···'}[m.k]||'···';
 d.innerHTML='<span class="tag">'+tag+'</span>';d.appendChild(document.createTextNode(txt));
 const s=stick(ops);ops.appendChild(d);
 while(ops.children.length>600)ops.removeChild(ops.firstChild);
 if(s)ops.scrollTop=ops.scrollHeight;});
es.addEventListener('shotinfo',e=>{const m=JSON.parse(e.data);
 $('shinfo').textContent=m.target+' · 第 '+m.n+' 张 · '+new Date().toLocaleTimeString();
 $('shot').onload=()=>{$('shinfo').textContent=m.target+' · 第 '+m.n+' 张 · '+new Date().toLocaleTimeString();};});
es.onerror=()=>{};
</script></body></html>"""

def kind(line):
    if line.startswith("[r") and "]" in line[:12]: return "round"
    if "[http]" in line[:10]: return "http"
    if "[shell]" in line[:10]: return "shell"
    if "[out]" in line[:10]: return "out"
    if "[rag]" in line[:10]: return "rag"
    if "[思考]" in line[:10]: return "think"      # 左栏已有全量，时间线跳过
    if "harness 账本" in line or "全部拿下" in line: return "final"
    return "m"

def latest_log():
    ls = [f for f in glob.glob(LOG_GLOB) if not os.path.basename(f).startswith("range_")]
    return max(ls, key=os.path.getmtime) if ls else None

SHOT_PNG = f"{RUN_DIR}/range_shot.png"
SHOT = {"target": "", "n": 0}          # 截图线程 ↔ SSE 共享状态

def shot_target():
    """从战报文件名解析靶场 URL：
    老格式 qwen_localhost_18100_0918_xxxx.log → http://localhost:18100/
    新格式 bigbang_0a1e..fb_web-security-academy_net__0919_1200.log → https://0a1e..fb.web-security-academy.net/"""
    lg = latest_log()
    b = os.path.basename(lg) if lg else ""
    mm = re.search(r"qwen_localhost_(\d+)_", b)
    if mm: return f"http://localhost:{mm.group(1)}/"
    mm = re.search(r"^[a-z0-9]+_(.+?)_+(\d{4})_(\d{4})\.log$", b)  # 0921r9 P2-1：`__` 要求双下划线而 run.sh 尾带 `/` 与否不定（NAME sed 尾 `/`→`_` 才凑出 `__`）——`_+` 兼容（report_mend r4 NEW-1 同款）
    if mm:
        tgt = mm.group(1).replace("_", ".")
        segs = tgt.split(".")
        if len(segs) == 5 and all(s.isdigit() for s in segs):
            tgt = ".".join(segs[:4]) + ":" + segs[4]
        elif len(segs) >= 2 and segs[-1].isdigit() and not (len(segs) == 4 and all(s.isdigit() for s in segs)):
            tgt = ".".join(segs[:-1]) + ":" + segs[-1]  # host_18090 类须还原 host:port（dashboard 截图打点才打对靶）
        tgt = tgt.replace("..", ".")
        h = tgt.split(":")[0]; p = h.split(".")  # 0921r10 P3：精确私网判定——"localhost" in tgt 误伤 mylocalhost.com、startswith("10.") 误伤 10.example.com（仅截图打点错 scheme，非主战）
        priv = h == "localhost" or (len(p) == 4 and all(x.isdigit() for x in p) and (p[0] in ("10", "127") or p[:2] == ["192", "168"] or (p[0] == "172" and p[1].isdigit() and 16 <= int(p[1]) <= 31)))  # 0922r15 E：补 172.16-31——漏判则私网靶打 https 截图白拍
        return ("http://" if priv else "https://") + tgt + "/"
    return ""

def shoot_loop():
    """Playwright chromium 常驻实例，每 5s 截一次靶场首页（snap firefox 已废弃：profile 锁 + 沙箱坑）"""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox", "--disable-gpu"])
        pg = b.new_page(viewport={"width": 1280, "height": 900})
        while True:
            tgt = shot_target()
            if tgt and tgt != SHOT["target"]:
                SHOT["target"] = tgt
            if tgt:
                try:
                    pg.goto(tgt, wait_until="load", timeout=15000)
                    pg.wait_for_timeout(1200)          # 等 SPA 渲染
                    pg.screenshot(path=SHOT_PNG)
                    SHOT["n"] += 1
                except Exception:
                    pass
            time.sleep(5)

def parse_last(d):
    out = d.get("out", "")
    head, _, body = out.partition("\n\n")
    lines = head.split("\n")
    status = lines[0] if lines else ""
    code = 0
    mm = re.match(r"HTTP (\d+)", status)
    if mm: code = int(mm.group(1))
    ct = ""
    for l in lines:
        if l.lower().startswith("content-type"): ct = l.split(":", 1)[1].strip()
    is_html = "html" in ct.lower() or body.lstrip()[:15].lower().startswith(("<!doctype", "<html"))
    base = "/".join(d.get("url", "http://localhost").split("/")[:3]).rstrip("/") + "/"  # 0921r13 #12：无路径 URL 缺尾斜杠致 iframe 相对路径解析偏移——urljoin 语义
    age = ""
    return {"method": d.get("method", "?"), "url": d.get("url", "?"), "status_line": status,
            "code": code, "html": is_html, "body": body[:120000], "base": base, "age": age}

class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        p = self.path.split("?")[0]  # Simple Browser 会带 ?id=xx&vscodeBrowserReqId=xx 再请求一次，按主体匹配
        if p == "/" or p in ("/index.html", "/index.htm"):
            b = PAGE.encode()
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
        elif p.startswith("/shot"):
            try:
                b = open(SHOT_PNG, "rb").read()
                self.send_response(200); self.send_header("Content-Type", "image/png")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Target", SHOT["target"]); self.end_headers(); self.wfile.write(b)
            except OSError:
                self.send_error(503, "no shot yet")
        elif p == "/api/stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache"); self.end_headers()
            self.sse()
        else:
            self.send_error(404)

    def sse(self):
        def send(ev, data):
            self.wfile.write(f"event: {ev}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode())
        tp, lp, logf, lh = 0, 0, None, ""
        _st, _sn = "", -1
        try:
            while True:
                try:
                    st = os.stat(THINK)
                    if st.st_size < tp: tp = 0
                    if st.st_size > tp:
                        with open(THINK, errors="ignore") as f:
                            f.seek(tp); chunk = f.read(); tp = f.tell()
                        if chunk: send("think", chunk)
                except OSError: pass
                nl = latest_log()
                if nl and nl != logf:
                    logf, lp = nl, 0; send("newlog", nl)
                if logf:
                    try:
                        st = os.stat(logf)
                        if st.st_size < lp: lp = 0
                        with open(logf, errors="ignore") as f:
                            f.seek(lp)
                            for line in f:
                                send("op", {"k": kind(line.rstrip()), "t": line.rstrip()[:600]})
                            lp = f.tell()
                    except OSError: pass
                # 页面视图：last_http.json 内容变化才推
                try:
                    with open(LAST_HTTP, encoding="utf-8") as f:
                        h = f.read()
                    if h and h != lh:
                        lh = h
                        p = parse_last(json.loads(h))
                        p["age"] = time.strftime("%H:%M:%S")
                        send("page", p)
                except (OSError, ValueError): pass
                # 截图状态广播（换靶/新截图）
                if SHOT["target"] and (SHOT["target"] != _st or SHOT["n"] != _sn):
                    _st, _sn = SHOT["target"], SHOT["n"]
                    send("shotinfo", {"target": _st, "n": _sn})
                self.wfile.write(b"event: ping\ndata: {}\n\n"); self.wfile.flush()
                time.sleep(0.5)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, fmt, *a):
        try:
            with open(os.path.join(RUN_DIR, "dashboard_access.log"), "a", encoding="utf-8") as _f:  # 0922r18 G：临时 /tmp 调试文件已入场——收编进 RUN_DIR（/tmp 重启即丢）；写失败不杀请求线程
                _f.write(f"{time.strftime('%H:%M:%S')} {self.address_string()} {fmt % a}\n")
        except OSError:
            pass

class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True; allow_reuse_address = True; address_family = socket.AF_INET6

if __name__ == "__main__":
    import threading
    threading.Thread(target=shoot_loop, daemon=True).start()
    print(f"[dashboard v3] http://localhost:{PORT} 思考 | 页面视图/靶场实况 | 时间线")
    # 双栈：绑 :: （Linux 默认 v6only=0，同时收 IPv4+IPv6）——浏览器把 localhost 解析成 ::1 也能连
    try:
        srv = S(("::", PORT), H)
    except OSError:
        srv = S(("0.0.0.0", PORT), H)
    srv.serve_forever()
