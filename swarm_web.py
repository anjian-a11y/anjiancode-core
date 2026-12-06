#!/usr/bin/env python3
import os
"""多兵合一观战台：5-6 agent 思考/黑板/flag/最近动作 一屏（swarm 编制 + 单兵场自动发现）。
数据源全本地文件：swarm_<host>/{graph.json,blackboard.jsonl,<slot>.launch.log,<slot>.think.md} + run/sess_*.json + pgrep 状态。
用法: ./venv/bin/python swarm_web.py [端口]   → http://localhost:12397  （?dir=swarm_xxx 指定战场）"""
import http.server, os, glob, json, time, re, subprocess, urllib.parse

RUN = os.path.expanduser("~/lrn/ai/run")
AIDIR = os.path.expanduser("~/lrn/ai")
PORT = int(os.sys.argv[1]) if len(os.sys.argv) > 1 else 12397

def _tail(path, n=30, kb=64):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2); sz = f.tell(); f.seek(max(0, sz - kb * 1024))
            return f.read().decode("utf-8", "ignore").splitlines()[-n:]
    except OSError:
        return []

def _alive(slot):
    r = subprocess.run(["pgrep", "-f", rf"attack\.py .*slot={slot}( |$)"],
                       capture_output=True)
    return r.returncode == 0

def _fill(card, swdir):
    """兵卡三源回落：sess（glob 最新）→ acts（swdir launch log 或 run/api_*.log）→ think（slot.md 或 think_latest）。"""
    logs = sorted(glob.glob(f"{RUN}/sess_api_{card['slot']}_*.json"), key=os.path.getmtime)
    if logs:
        try:
            d = json.load(open(logs[-1]))
            card["round"] = f"r{d.get('round', '?')}"
            card["flags"] = d.get("flags") or card["flags"]
            card["vulns"] = [f"{v.get('grade','P?')} {v.get('type')} @ {(v.get('endpoint') or '/')[:46]}"
                             for v in (d.get("vulns") or [])][-6:]
        except Exception: pass
    ll = f"{swdir}/{card['slot']}.launch.log" if swdir else ""
    if not ll or not os.path.exists(ll):
        ll = (sorted(glob.glob(f"{RUN}/api_{card['slot']}_*.log"), key=os.path.getmtime) or [""])[-1]
    card["acts"] = [l.strip()[:150] for l in _tail(ll, 6, 16) if l.strip()]
    tp = f"{swdir}/{card['slot']}.think.md" if swdir else ""
    if tp and os.path.exists(tp):
        card["think"] = _tail(tp, 22, 12)
    else:
        # 单兵：think_latest 软链会被后启动的兵抢走 → 从进程 fd 精确锁定该兵自己的 think 文件
        card["think"] = []
        pid = card.get("pid")
        if pid:
            for fd in os.listdir(f"/proc/{pid}/fd"):
                try: t = os.readlink(f"/proc/{pid}/fd/{fd}")
                except OSError: continue
                if "/think_" in t and t.endswith(".md") and "latest" not in t:
                    card["think"] = _tail(t, 22, 12); break
        if not card["think"]:
            card["think"] = _tail(os.path.expanduser("~/lrn/think_latest.md"), 22, 12)

def _state(swdir):
    st = {"dir": os.path.basename(swdir or "") or "单兵场", "slots": [], "board": [], "sum": {}}
    flags_all, grades = [], {}
    # ── swarm 编制场 ──
    if swdir and os.path.isdir(swdir):
        try: slots = sorted(json.load(open(f"{swdir}/graph.json")).keys())
        except Exception: slots = []
        if not slots:  # graph 未落 → 按 launch log/sess 推
            slots = sorted({os.path.basename(p).split("_")[2] for p in glob.glob(f"{RUN}/sess_api_*") if "_" in os.path.basename(p)[9:]})
        for slot in slots:
            st["slots"].append({"slot": slot, "alive": _alive(slot), "round": "-", "flags": [],
                                "vulns": [], "acts": [], "think": [], "src": "swarm"})
        for l in _tail(f"{swdir}/blackboard.jsonl", 60, 120):
            try:
                b = json.loads(l)
                st["board"].append(f"[{b.get('from','?')}/{b.get('kind','?')}] {str(b.get('text',''))[:200]}")
            except Exception: pass
    # ── 单兵场（无 swarm 目录的活 attack.py）──
    seen = {c["slot"] for c in st["slots"]}
    r = subprocess.run(["pgrep", "-af", r"attack\.py "], capture_output=True, text=True)
    for ln in (r.stdout or "").splitlines():
        m = re.search(r"attack\.py (\S+).*slot=(\w+)", ln)
        if not m or m.group(2) in seen: continue
        st["slots"].append({"slot": m.group(2), "alive": True, "round": "-", "flags": [],
                            "vulns": [], "acts": [], "think": [], "src": m.group(1),
                            "pid": ln.split()[0]})
    for c in st["slots"]: _fill(c, swdir)
    for c in st["slots"]:
        flags_all += c["flags"]
    uniq = {}  # 洞指纹去重（多兵复现同洞只计一次，取最高档）：vulns 串格式 "P1 deser @ /"
    for c in st["slots"]:
        for v in c["vulns"]:
            g, _, rest = v.partition(" ")
            uniq[rest.strip()] = max(uniq.get(rest.strip(), ""), g)
    for rest, g in uniq.items(): grades[g] = grades.get(g, 0) + 1
    st["sum"] = {"flags": len(flags_all), "flagtxt": flags_all[:8], "grades": grades,
                 "vulns": sum(grades.values()), "ts": time.strftime("%H:%M:%S")}
    return st

PAGE = r"""<!doctype html><html><head><meta charset="utf-8">
<title>Swarm 多兵观战台</title>
<style>
:root{--bg:#f6f8fa;--pan:#ffffff;--bd:#d0d7de;--fg:#1f2328;--dim:#57606a;
--cy:#0969da;--yl:#9a6700;--gr:#1a7f37;--pu:#8250df;--rd:#cf222e}
*{box-sizing:border-box;margin:0}
body{background:var(--bg);color:var(--fg);font:13px/1.45 "SFMono-Regular",Consolas,monospace;height:100vh;display:flex;flex-direction:column;overflow:hidden}
#bar{display:flex;gap:18px;align-items:center;padding:7px 14px;background:var(--pan);border-bottom:1px solid var(--bd);flex-wrap:wrap}
#bar b{color:var(--cy)} .badge{padding:1px 9px;border-radius:10px;font-size:12px;font-weight:600}
.P0{background:#ffebe9;color:#cf222e;border:1px solid #ff8182}.P1{background:#fff8c5;color:#9a6700;border:1px solid #d4a72c}
.P2{background:#ddf4ff;color:#0969da;border:1px solid #54aeff}.P3{background:#eaeef2;color:#57606a;border:1px solid #afb8c1}
#main{flex:1;display:flex;min-height:0}
#grid{flex:1;display:grid;grid-template-columns:repeat(auto-fill,minmax(390px,1fr));gap:8px;padding:8px;overflow-y:auto;align-content:start}
.card{background:var(--pan);border:1px solid var(--bd);border-radius:8px;display:flex;flex-direction:column;min-height:300px;max-height:520px}
.chead{display:flex;align-items:center;gap:8px;padding:6px 10px;border-bottom:1px solid var(--bd)}
.dot{width:8px;height:8px;border-radius:50%;flex:none}
.on{background:#1a7f37;box-shadow:0 0 6px #4ac26b}.off{background:#cf222e}
.cname{font-weight:700;color:#1f2328}.cinfo{color:var(--dim);font-size:11.5px}
.fchips{margin-left:auto;display:flex;gap:4px;flex-wrap:wrap;justify-content:flex-end}
.fc{background:#dafbe1;color:#1a7f37;border:1px solid #4ac26b;padding:0 7px;border-radius:9px;font-size:10.5px;max-width:170px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.acts{padding:4px 10px;border-bottom:1px dashed #d8dee4;font-size:11.5px;color:var(--dim);max-height:118px;overflow-y:auto;white-space:nowrap}
.acts div{overflow:hidden;text-overflow:ellipsis} .acts .t{color:#0969da}
.vulns{padding:3px 10px;font-size:11.5px;max-height:86px;overflow-y:auto}
.vulns div{color:#9a6700;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.think{flex:1;overflow-y:auto;padding:6px 10px;white-space:pre-wrap;word-break:break-all;color:#0550ae;font-size:11.8px;opacity:.95}
#side{width:390px;flex:none;border-left:1px solid var(--bd);display:flex;flex-direction:column;background:#f6f8fa}
#side h3{padding:6px 12px;color:var(--dim);font-size:12px;border-bottom:1px solid var(--bd);background:var(--pan)}
#board{flex:1;overflow-y:auto;padding:6px 12px;font-size:11.8px}
#board div{padding:2px 0;border-bottom:1px dashed #d8dee4;color:#8250df;word-break:break-all}
::-webkit-scrollbar{width:8px}::-webkit-scrollbar-thumb{background:#c4cdd5;border-radius:4px}
</style></head><body>
<div id="bar"><span>战场 <b id="dir">-</b></span><span>更新 <b id="ts">-</b></span>
<span>旗 <b id="nflags">0</b>/<b id="vulns">0</b> 战果</span><span id="grades"></span><span id="flagtxt" style="color:var(--gr);font-size:11.5px"></span></div>
<div id="main"><div id="grid"></div>
<div id="side"><h3>黑板 blackboard</h3><div id="board"></div></div></div>
<script>
let cur={};
async function tick(){
 try{
  const r=await fetch('/api/state?'+location.search.slice(1));cur=await r.json();
  document.getElementById('dir').textContent=cur.dir;
  document.getElementById('ts').textContent=cur.sum.ts;
  document.getElementById('nflags').textContent=cur.sum.flags;
  document.getElementById('vulns').textContent=cur.sum.vulns;
  document.getElementById('grades').innerHTML=Object.entries(cur.sum.grades)
    .map(([g,n])=>`<span class="badge ${g}">${g}×${n}</span>`).join('');
  document.getElementById('flagtxt').textContent=(cur.sum.flagtxt||[]).join(' ');
  const g=document.getElementById('grid');
  for(const c of cur.slots){
    let el=document.getElementById('c_'+c.slot);
    if(!el){el=document.createElement('div');el.id='c_'+c.slot;el.className='card';
      el.innerHTML=`<div class="chead"><span class="dot"></span><span class="cname">${c.slot}</span>
        <span class="cinfo"></span><span class="fchips"></span></div>
        <div class="acts"></div><div class="vulns"></div><div class="think"></div>`;
      g.appendChild(el);}
    el.querySelector('.dot').className='dot '+(c.alive?'on':'off');
    el.querySelector('.cinfo').textContent=`${c.round} ${c.src}`;
    const fc=el.querySelector('.fchips');
    const nh=c.flags.map(f=>`<span class="fc" title="${f}">${f}</span>`).join('');
    if(fc.innerHTML!==nh)fc.innerHTML=nh;
    setIf(el.querySelector('.acts'),c.acts.map(l=>{
      const m=l.match(/^(\[[^\]]*\]\s*)?(\[\w+\])\s*(.*)/);
      return m?`<div><span class="t">${m[2]}</span> ${esc(m[3].slice(0,120))}</div>`:`<div>${esc(l.slice(0,130))}</div>`;
    }).join(''));
    setIf(el.querySelector('.vulns'),c.vulns.map(v=>`<div>${esc(v)}</div>`).join(''));
    const th=el.querySelector('.think'),nt=c.think.join('\n')||'（等待思考流…）';
    if(th.dataset.h!==String(nt.length)){th.dataset.h=String(nt.length);th.textContent=nt;th.scrollTop=th.scrollHeight;}
  }
  const bd=document.getElementById('board'),nb=cur.board.join('\n');
  if(bd.dataset.h!==String(nb.length)){bd.dataset.h=String(nb.length);
    bd.innerHTML=cur.board.map(x=>`<div>${esc(x)}</div>`).join('');bd.scrollTop=bd.scrollHeight;}
 }catch(e){}
}
function esc(s){return (s||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function setIf(el,h){if(el.innerHTML!==h)el.innerHTML=h}
tick();setInterval(tick,3000);
</script></body></html>"""

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/api/state":
            q = urllib.parse.parse_qs(u.query)
            dirs = sorted(glob.glob(f"{RUN}/swarm_*"), key=os.path.getmtime)
            d = (q.get("dir") or [dirs[-1] if dirs else ""])[0]
            body = json.dumps(_state(d if d and os.path.isdir(d) else None)).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
        else:
            body = PAGE.encode()
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

if __name__ == "__main__":
    print(f"swarm 观战台 → http://localhost:{PORT}")
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
