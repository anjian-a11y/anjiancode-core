#!/usr/bin/env python3
import os
# warroom.py —— 战场指挥台（类 IDE 单文件 Web 服务，端口 12398）
# 功能：列场 / 发动蜂窝 / 发动单点 / 拉起靶场 / 断点重续 / 停场保存断点 / BigBang 主脑对话
# 只指挥不代跑：包装调用 run.sh / swarm.sh / 靶场脚本，绝不修改它们本体
import json, os, re, glob, subprocess, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AI   = os.path.expanduser("~/lrn/ai")
RUN  = f"{AI}/run"
PORT = 12398
BRAIN_URL = os.environ.get("WARROOM_BRAIN", "http://127.0.0.1:18087/v1/chat/completions")
LABS = {
    "pygoat": {"url": "http://127.0.0.1:18090", "name": "pyGoat (Django 漏洞练习场)",
               "cmd": "cd ~/lrn/ai/pyGoat && nohup ../pygoat_venv/bin/python manage.py runserver 127.0.0.1:18090 --noreload > ../run/pygoat_18090.log 2>&1 &"},
    "dsvw":   {"url": "http://127.0.0.1:65412", "name": "DSVW (单文件极简靶场)",
               "cmd": "nohup python3 dsvw.py > run/dsvw.log 2>&1 &"},
}

def sh(cmd, timeout=6):
    """同步小命令（pgrep/kill 探测类），超时返回空"""
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout).stdout
    except Exception:
        return ""

def fire(cmd, tag):
    """异步发射：nohup 脱离会话，绝不阻塞 Web 服务；动作落 warroom.log 留痕"""
    subprocess.Popen(cmd, shell=True, cwd=AI, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    with open(f"{RUN}/warroom.log", "a") as f:
        f.write(f"{time.strftime('%m%d %H:%M:%S')} [{tag}] {cmd}\n")

def ts():
    return time.strftime("%m%d_%H%M%S")

# ---------- 场况采集 ----------
_sess_cache = {}
def parse_sess(path):
    """sess 断点文件解析（带 mtime 缓存，避免 2s 轮询反复 json.load 大文件）"""
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (st.st_mtime, st.st_size)
    hit = _sess_cache.get(path)
    if hit and hit[0] == key:
        return hit[1]
    info = {}
    if st.st_size < 10_000_000:  # 超大断点文件只显示文件名
        try:
            d = json.load(open(path))
            flags = d.get("flags") or d.get("found") or []
            info = {"round": d.get("round"), "nflags": len(flags) if isinstance(flags, (list, tuple)) else flags,
                    "url": d.get("target") or d.get("url") or d.get("base_url")}
            if not info["url"]:  # URL 藏在首条 system 消息里（如 https://x.tld）
                msgs = d.get("messages") or []
                if msgs:
                    c = msgs[0].get("content") or ""
                    if isinstance(c, list):
                        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict))
                    m = re.search(r"https?://[^\s\\\"']+", str(c))
                    if m:
                        info["url"] = m.group(0)
        except Exception:
            pass
    _sess_cache[path] = (key, info)
    return info

def proc_env(pid, key):
    """读 /proc/pid/environ 取环境变量（attack.py 的 ENGINE 不在 cmdline 里）"""
    out = sh(f"tr '\\0' '\\n' < /proc/{pid}/environ 2>/dev/null | grep '^ {key}='".replace("^ ", "^"), 3)
    for line in out.splitlines():
        if line.startswith(key + "="):
            return line.split("=", 1)[1]
    return ""

def latest_log(engine, url):
    """给场配日志：run/ 下名字含 engine 且 mtime 最新的 .log"""
    name_hint = url.split("//")[-1].split("/")[0].replace(":", "_") if url else ""
    best, bt = "", 0
    for p in glob.glob(f"{RUN}/*.log"):
        base = os.path.basename(p)
        if engine not in base:
            continue
        if name_hint and name_hint not in base and engine not in base:
            continue
        t = os.path.getmtime(p)
        if t > bt:
            best, bt = p, t
    return best

def _swarm_ancestor(pid, depth=5):
    """追父进程链：祖上有 swarm_master/swarm.sh 则返回其 cmdline（含靶 URL），否则 None"""
    p = str(pid)
    for _ in range(depth):
        try:
            with open(f"/proc/{p}/stat") as f:
                ppid = f.read().rsplit(")", 1)[1].split()[1]
        except (OSError, IndexError):
            return None
        if ppid == "0" or ppid == p:
            return None
        try:
            with open(f"/proc/{ppid}/cmdline", "rb") as f:
                cl = f.read().decode(errors="replace")
        except OSError:
            return None
        if "swarm_master" in cl or "swarm.sh" in cl:
            return cl
        p = ppid
    return None


def _host_key(url_or_cmd):
    """URL/cmdline → swarm 目录键：取 host，:./ 全转 _（对齐 swarm.sh 的 HOST 规则）"""
    m = re.search(r'https?://([^/?#\s]+)', url_or_cmd or "")
    if not m:
        return ""
    return re.sub(r'[:/.]', '_', m.group(1))


def battles():
    out = {"active": [], "sessions": [], "swarms": []}
    # 活跃单点场：跳过 timeout 包装行；蜂窝兵归蜂窝（按父链 master 的靶 host 计数）
    swarm_hosts, swarm_pids, swarm_master = {}, {}, {}
    for line in sh("pgrep -af 'swarm_master\\.py' | grep -v grep").splitlines():
        parts = line.split()
        if not parts:
            continue
        hk = _host_key(next((w for w in parts if w.startswith("http")), ""))
        if hk:
            swarm_master[hk] = int(parts[0])
    for line in sh("pgrep -af 'attack\\.py' | grep -v grep").splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        pid = parts[0]
        if parts[1].endswith("timeout"):  # timeout 包装行（同战场的看门壳）
            continue
        url = next((w for w in parts if w.startswith("http")), "")
        if not url:
            continue
        master = _swarm_ancestor(pid)
        if master:
            hk = _host_key(master) or _host_key(url)
            swarm_hosts[hk] = swarm_hosts.get(hk, 0) + 1
            swarm_pids.setdefault(hk, []).append(int(pid))
            continue
        slot = ""
        m = re.search(r"slot=(\S+)", line)
        if m:
            slot = m.group(1)
        engine = proc_env(pid, "ENGINE") or "bigbang"
        out["active"].append({"pid": int(pid), "engine": engine, "url": url, "slot": slot,
                              "log": latest_log(engine, url), "cmd": " ".join(parts[1:6])})
    # 断点场（可续跑）
    now = time.time()
    for p in sorted(glob.glob(f"{RUN}/sess_*.json"), key=os.path.getmtime, reverse=True)[:30]:
        base = os.path.basename(p)
        info = parse_sess(p)
        out["sessions"].append({"file": base, "mtime": int(now - os.path.getmtime(p)),
                                "round": info.get("round"), "nflags": info.get("nflags"),
                                "url": info.get("url")})
    # 蜂窝场（兵数 = 父链归队的真实蜂窝兵，按 swarm 目录键匹配；live = 进程实据，非 mtime 猜测）
    for d in sorted(glob.glob(f"{RUN}/swarm_*/"), key=os.path.getmtime, reverse=True)[:15]:
        hk = os.path.basename(d.rstrip("/")).removeprefix("swarm_")
        live = bool(swarm_master.get(hk) or swarm_hosts.get(hk))
        logs = sorted(glob.glob(d + "*.log"), key=os.path.getmtime)
        out["swarms"].append({"dir": os.path.basename(d.rstrip("/")), "live": live,
                              "log": logs[-1] if logs else "",
                              "n_soldiers": swarm_hosts.get(hk, 0),
                              "master_pid": swarm_master.get(hk, 0),
                              "pids": swarm_pids.get(hk, [])})
    return out

def probe(url, timeout=2):
    try:
        urllib.request.urlopen(url, timeout=timeout)
        return True
    except urllib.request.HTTPError:
        return True  # 4xx/5xx 也算活着
    except Exception:
        return False

# ---------- 前端页面 ----------
PAGE = """<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8">
<title>warroom · 战场指挥台</title>
<style>
:root{--bg:#14161a;--pan:#1c1f26;--pan2:#22262f;--fg:#cdd3dd;--dim:#7a828e;--acc:#4f9cf9;--ok:#3ecf6f;--warn:#e8b13f;--dead:#5a6068;--line:#2a2f39}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--fg);font:13px/1.5 'Cascadia Code',Consolas,monospace;height:100vh;display:flex;flex-direction:column}
header{display:flex;align-items:center;gap:12px;padding:8px 14px;background:var(--pan);border-bottom:1px solid var(--line)}
header h1{font-size:15px;letter-spacing:2px}
#brainlamp{width:10px;height:10px;border-radius:50%;background:#d33;display:inline-block}
#brainstate{color:var(--dim);font-size:12px}
main{flex:1;display:grid;grid-template-columns:300px 1fr;grid-template-rows:1fr 260px;gap:8px;padding:8px;min-height:0}
#left{grid-row:1/3;background:var(--pan);border:1px solid var(--line);overflow-y:auto;padding:6px}
.card{background:var(--pan2);border:1px solid var(--line);border-radius:4px;margin:4px 0;padding:6px 8px;cursor:pointer}
.card.sel{border-color:var(--acc)}
.card .t{display:flex;justify-content:space-between;align-items:center}
.dot{width:8px;height:8px;border-radius:50%;display:inline-block;margin-right:6px}
.dot.live{background:var(--ok);box-shadow:0 0 6px var(--ok)}
.dot.sess{background:var(--dead)}
.dot.swarm{background:var(--warn)}
.card .u{color:var(--dim);font-size:11px;word-break:break-all}
#right-top{background:var(--pan);border:1px solid var(--line);display:flex;flex-direction:column;min-height:0}
#tabs{display:flex;border-bottom:1px solid var(--line)}
#tabs button{background:none;border:none;color:var(--dim);padding:8px 16px;cursor:pointer;font:inherit}
#tabs button.on{color:var(--acc);border-bottom:2px solid var(--acc)}
.tabpane{display:none;padding:12px;overflow-y:auto;flex:1}
.tabpane.on{display:block}
label{display:block;color:var(--dim);margin:8px 0 3px;font-size:12px}
input,select{background:var(--bg);border:1px solid var(--line);color:var(--fg);padding:6px 8px;border-radius:3px;font:inherit;width:100%}
button.act{background:#2b4a75;border:1px solid var(--acc);color:#dfe9f7;padding:6px 14px;border-radius:3px;cursor:pointer;font:inherit;margin-top:10px}
button.act:hover{background:#33598c}
button.act.red{background:#5c2b2b;border-color:#a33}
.row{display:flex;gap:8px}.row>*{flex:1}
#chatlog{background:var(--bg);border:1px solid var(--line);border-radius:4px;padding:8px;height:180px;overflow-y:auto;white-space:pre-wrap;font-size:12px}
#logview{grid-column:2;background:var(--pan);border:1px solid var(--line);overflow-y:auto;padding:8px;font-size:12px;white-space:pre-wrap;color:#a8b3c2}
#lablist .card{cursor:default}
.ok-text{color:var(--ok)}.dead-text{color:var(--dead)}
#toast{position:fixed;bottom:16px;right:16px;background:#2f3a2f;border:1px solid var(--ok);padding:8px 14px;border-radius:4px;display:none}
</style></head><body>
<header><h1>WARROOM</h1><span>战场指挥台</span>
  <span style="margin-left:auto" id="brainlamp"></span><span id="brainstate">BigBang 探测中…</span></header>
<main>
  <div id="left">
    <div style="color:var(--dim);padding:4px">活跃单点场</div><div id="list-active"></div>
    <div style="color:var(--dim);padding:4px;margin-top:8px">蜂窝场</div><div id="list-swarms"></div>
    <div style="color:var(--dim);padding:4px;margin-top:8px">断点场（可续跑）</div><div id="list-sess"></div>
  </div>
  <div id="right-top">
    <div id="tabs">
      <button class="on" data-t="fire">发射台</button>
      <button data-t="brain">主脑对话</button>
      <button data-t="lab">靶场</button>
    </div>
    <div class="tabpane on" id="pane-fire">
      <div class="row">
        <div><label>靶 URL（如 http://127.0.0.1:18090）</label><input id="f-url" value="http://127.0.0.1:18090"></div>
        <div style="flex:0 0 120px"><label>引擎</label><select id="f-engine"><option>bigbang</option><option>bonsai</option></select></div>
        <div style="flex:0 0 100px"><label>slot（单点并发位）</label><input id="f-slot" placeholder="留空"></div>
      </div>
      <button class="act" onclick="api('fire',{url:v('f-url'),engine:v('f-engine'),slot:v('f-slot')})">发动单点攻击</button>
      <button class="act" onclick="api('swarm',{url:v('f-url')})">发动蜂窝（recon+exploit）</button>
      <label>蜂窝兵种（逗号分隔，默认 recon,exploit）</label><input id="f-agents" value="recon,exploit">
      <label>断点重续（填靶 URL，按当前列表里的场选）</label>
      <div class="row"><input id="f-resume-url" placeholder="http://...">
        <div style="flex:0 0 110px"><select id="f-resume-mode"><option value="single">单点 resume</option><option value="swarm">蜂窝 resume</option></select></div></div>
      <button class="act" onclick="api('resume',{url:v('f-resume-url'),mode:v('f-resume-mode')})">断点重续</button>
    </div>
    <div class="tabpane" id="pane-brain">
      <div id="chatlog">BigBang 主脑就绪后可直接对话指挥。</div>
      <div class="row" style="margin-top:8px"><input id="chatin" placeholder="对主脑说…" onkeydown="if(event.key=='Enter')chatsend()"><button class="act" style="margin:0;flex:0 0 80px" onclick="chatsend()">发送</button></div>
    </div>
    <div class="tabpane" id="pane-lab"><div id="lablist"></div></div>
  </div>
  <div id="logview">（选中左栏任意场查看实时日志）</div>
</main>
<div id="toast"></div>
<script>
let selLog = '';
const v = id => document.getElementById(id).value.trim();
const $ = id => document.getElementById(id);
function toast(msg){const t=$('toast');t.textContent=msg;t.style.display='block';setTimeout(()=>t.style.display='none',3500)}
async function api(name, body){
  const r = await fetch('/api/'+name, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const j = await r.json().catch(()=>({}));
  toast(j.ok ? ('[OK] '+(j.detail||'')) : ('[FAIL] '+(j.error||JSON.stringify(j))));
  setTimeout(refresh, 1200); return j;
}
async function refresh(){
  const j = await fetch('/api/battles').then(r=>r.json());
  const mk = (c, html, log) => `<div class="card ${c}" onclick="pick('${log||''}',this)">${html}</div>`;
  $('list-active').innerHTML = j.active.map(b =>
    `<div class="card" onclick="pick('${b.log}',this)">
      <div class="t"><span><span class="dot live"></span>${b.engine}${b.slot?'·'+b.slot:''} pid=${b.pid}</span>
      <button class="act red" style="margin:0;padding:2px 8px" onclick="event.stopPropagation();stopBtl(${b.pid},'${b.url}')">停</button></div>
      <div class="u">${b.url||''}</div></div>`).join('') || '<div class="u" style="color:var(--dead);padding:4px">无</div>';
  $('list-swarms').innerHTML = j.swarms.map(s =>
    `<div class="card" onclick="pick('${s.log}',this)">
      <div class="t"><span><span class="dot swarm"></span>${s.dir}</span><span>${s.live?'LIVE':'结束'}${s.n_soldiers?' 兵x'+s.n_soldiers:''}</span></div></div>`).join('')
    || '<div class="u" style="color:var(--dead);padding:4px">无</div>';
  $('list-sess').innerHTML = j.sessions.map(s =>
    `<div class="card" onclick="pick(os.path.expanduser("'~/lrn/ai/run/${s.file}'"),this)">
      <div class="t"><span><span class="dot sess"></span>${s.file.replace('sess_','').replace('.json','')}</span>
      <span>r${s.round??'-'}·旗${s.nflags??'-'}·${Math.floor(s.mtime/60)}分前</span></div>
      ${s.url?`<div class="u">${s.url}</div>`:''}
      <button class="act" style="margin:6px 0 0" onclick="event.stopPropagation();resumeSess('${(s.url||'').replace(/'/g,"\\\\'")}')">续跑</button></div>`).join('')
    || '<div class="u" style="color:var(--dead);padding:4px">无</div>';
}
function stopBtl(pid, url){
  if(!confirm('停场并保存断点?\\n'+(url||pid))) return;
  api('stop',{pids:[pid]});
}
function resumeSess(url){ if(!url) return toast('该断点无 url 字段,手动填发射台'); $('f-resume-url').value=url; api('resume',{url,mode:'single'}); }
function pick(log, el){
  document.querySelectorAll('.card').forEach(c=>c.classList.remove('sel'));
  el && el.classList.add('sel'); selLog = log || '';
}
setInterval(async()=>{
  if(selLog && selLog.includes('/lrn/')){
    const t = await fetch('/api/log?src='+encodeURIComponent(selLog)).then(r=>r.text()).catch(()=>'');
    const lv = $('logview'); if(t){ lv.textContent = t; lv.scrollTop = lv.scrollHeight; }
  }
}, 3000);
// 主脑对话
const hist = [];
async function chatsend(){
  const q = v('chatin'); if(!q) return; $('chatin').value='';
  hist.push({role:'user',content:q});
  $('chatlog').textContent += '\\n[你] '+q+'\\n[主脑] …';
  try{
    const r = await fetch('/api/brain',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({messages:hist})});
    const j = await r.json();
    const a = j.reply || j.error || '(空)';
    hist.push({role:'assistant',content:a});
    $('chatlog').textContent = $('chatlog').textContent.replace(/\\n\\[主脑\\] …$/,'') + '\\n[主脑] '+a+'\\n';
  }catch(e){ $('chatlog').textContent += '\\n[错误] '+e+'\\n'; }
  $('chatlog').scrollTop = 1e9;
}
// 靶场
async function refreshLab(){
  const j = await fetch('/api/lab').then(r=>r.json());
  $('lablist').innerHTML = Object.entries(j.labs||{}).map(([k,l]) =>
    `<div class="card"><div class="t"><span>${l.name}</span>
     <span class="${l.up?'ok-text':'dead-text'}">${l.up?'在线':'离线'}</span></div>
     <div class="u">${l.url}</div>
     ${l.up?'':`<button class="act" onclick="api('lab',{name:'${k}'})">拉起</button>`}</div>`).join('');
}
document.querySelectorAll('#tabs button').forEach(b => b.onclick = () => {
  document.querySelectorAll('#tabs button').forEach(x=>x.classList.remove('on'));
  document.querySelectorAll('.tabpane').forEach(x=>x.classList.remove('on'));
  b.classList.add('on'); $('pane-'+b.dataset.t).classList.add('on');
  if(b.dataset.t==='lab') refreshLab();
});
async function brainLamp(){
  const j = await fetch('/api/brain',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({messages:[{role:'user',content:'ping'}]})}).then(r=>r.json()).catch(()=>({}));
  const up = j && j.reply;
  $('brainlamp').style.background = up ? 'var(--ok)' : '#d33';
  $('brainstate').textContent = up ? 'BigBang 在线' : 'BigBang 18085 离线';
}
refresh(); setInterval(refresh, 2000);
brainLamp(); setInterval(brainLamp, 30000);
refreshLab(); setInterval(refreshLab, 15000);
</script></body></html>"""

# ---------- HTTP 服务 ----------
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):  # 静默访问日志
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/" or self.path.startswith("/index"):
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/battles":
            self._json(battles())
        elif self.path.startswith("/api/log?src="):
            from urllib.parse import parse_qs, unquote
            src = unquote(parse_qs(self.path.split("?", 1)[1]).get("src", [""])[0])
            if not src.startswith(os.path.expanduser("~/lrn/")):  # 入口收口：只放行 lrn 内文件
                self._json({"error": "路径不合法"}, 403)
                return
            if not os.path.isfile(src):
                self._json({"error": "文件不存在"}, 404)
                return
            try:
                lines = open(src, errors="replace").readlines()[-200:]
            except OSError as e:
                self._json({"error": str(e)}, 500)
                return
            body = "".join(lines).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/lab":
            labs = {k: {"name": v["name"], "url": v["url"], "up": probe(v["url"])} for k, v in LABS.items()}
            self._json({"labs": labs})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            self._json({"error": "bad json"}, 400)
            return
        p = self.path
        if p == "/api/fire":
            url, engine = body.get("url", "").strip(), body.get("engine", "bigbang").strip() or "bigbang"
            slot = body.get("slot", "").strip()
            if not url.startswith("http"):
                self._json({"error": "url 必须以 http 开头"}, 400)
                return
            extra = f"slot={slot}" if slot else ""
            logf = f"run/ui_fire_{ts()}.log"
            fire(f"echo '' | nohup env ENGINE={engine} ./run.sh {url} {extra}".strip() + f" > {logf} 2>&1 &", "FIRE")
            self._json({"ok": True, "detail": f"{engine} 单点已发射 → {logf}"})
        elif p == "/api/swarm":
            url = body.get("url", "").strip()
            agents = body.get("agents", "").strip()
            if not url.startswith("http"):
                self._json({"error": "url 必须以 http 开头"}, 400)
                return
            extra = f"agents={agents}" if agents else ""
            logf = f"run/ui_swarm_{ts()}.log"
            fire(f"echo '' | nohup ./swarm.sh {url} {extra}".strip() + f" > {logf} 2>&1 &", "SWARM")
            self._json({"ok": True, "detail": f"蜂窝已发射 → {logf}"})
        elif p == "/api/resume":
            url = body.get("url", "").strip()
            mode = body.get("mode", "single")
            if not url.startswith("http"):
                self._json({"error": "url 必须以 http 开头"}, 400)
                return
            logf = f"run/ui_resume_{ts()}.log"
            script = "./run.sh" if mode == "single" else "./swarm.sh"
            fire(f"echo '' | nohup {script} {url} resume > {logf} 2>&1 &", "RESUME")
            self._json({"ok": True, "detail": f"断点重续已发射({mode}) → {logf}"})
        elif p == "/api/stop":
            pids = body.get("pids") or []
            if not isinstance(pids, list) or not all(str(x).isdigit() for x in pids):
                self._json({"error": "pids 必须是数字数组"}, 400)
                return
            for pid in pids:
                subprocess.run(["kill", "-INT", str(pid)], capture_output=True)
            with open(f"{RUN}/warroom.log", "a") as f:
                f.write(f"{time.strftime('%m%d %H:%M:%S')} [STOP] INT -> {pids}\n")
            self._json({"ok": True, "detail": f"已发 SIGINT: {pids}（attack.py 收割后写断点退出）"})
        elif p == "/api/lab" and body.get("name") in LABS:
            name = body["name"]
            if probe(LABS[name]["url"]):
                self._json({"ok": True, "detail": f"{name} 已在线，无需拉起"})
                return
            fire(LABS[name]["cmd"], f"LAB-{name}")
            self._json({"ok": True, "detail": f"{name} 拉起命令已发（等 10s 探活）"})
        elif p == "/api/brain":
            msgs = body.get("messages") or []
            if not isinstance(msgs, list) or not msgs:
                self._json({"error": "messages 为空"}, 400)
                return
            try:
                req = urllib.request.Request(BRAIN_URL,
                    data=json.dumps({"messages": msgs, "max_tokens": 2048, "temperature": 0.4,
                                     "model": os.environ.get("BRAIN_MODEL", "bonsai")}).encode(),
                    headers={"Content-Type": "application/json"})
                r = json.load(urllib.request.urlopen(req, timeout=300))
                self._json({"reply": (r["choices"][0]["message"].get("content") or "").strip()[:4000]})
            except Exception as e:
                self._json({"error": f"BigBang 18085 不在线: {e}"}, 502)
        else:
            self._json({"error": "not found"}, 404)

if __name__ == "__main__":
    os.makedirs(RUN, exist_ok=True)
    print(f"warroom 指挥台: http://127.0.0.1:{PORT}  (BigBang 主脑: 18085)")
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
