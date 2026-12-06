#!/usr/bin/env python3
import os
# 全量.json → 交互 HTML（双视图）：pxv_html.py <全量.json>
# 视图1 tag 统计（次数+中文，复用 /tmp 翻译 memo）；视图2 角色列表（star lora 挂/没挂拆计数）
import json, re, sys, html, collections

src = sys.argv[1]
data = json.load(open(src))
rows = data["rows"]
out = src.rsplit(".", 1)[0].rsplit("_", 1)[0] + "_交互表.html"

NEG_RE = re.compile(r"Negative prompt:\s*")
CHARS = {l.strip().lower().replace("_", "") for l in open(os.path.expanduser("~/lrn/ai/hsr_chars.txt")) if l.strip()}
xlate = {}
try:
    for line in open(os.path.expanduser("~/lrn/out/pxv_tag_xlate.jsonl")):
        if line.strip():
            d = json.loads(line)
            xlate[d["t"]] = d["zh"]
except FileNotFoundError:
    pass

def split_tags(s):
    """括号深度感知切分：\( \) 转义不计深度，( … , … ) 内逗号不切"""
    out, buf, depth, i = [], [], 0, 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            buf.append(s[i:i+2]); i += 2; continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth = max(0, depth - 1)
        if c == "," and depth == 0:
            out.append("".join(buf).strip()); buf = []
        else:
            buf.append(c)
        i += 1
    if buf:
        out.append("".join(buf).strip())
    return [t for t in out if t]

def strip_w(t):
    """剥括号加权壳：(tag:1.2)→tag，可嵌套"""
    m = re.match(r"^\((.+)\)(?::[\d.]+)?$", t)
    while m and "(" not in m.group(1).replace("\\(", "").replace("\\)", ""):
        t = m.group(1).strip()
        m = re.match(r"^\((.+)\)(?::[\d.]+)?$", t)
    return t

stat = collections.Counter()
char_star = collections.Counter()   # 角色 → 挂 star lora 件数
char_nos = collections.Counter()    # 角色 → 没挂件数
for r in rows:
    desc = r["desc"] or ""
    m = NEG_RE.search(desc)
    cfg_m = re.search(r"(?:^|\n)((?:Steps|Denoising strength)[^\n]*)", desc)
    pos = desc[:m.start()] if m else (desc[:cfg_m.start()] if cfg_m else desc)
    pos = " ".join(ln for ln in pos.split("\n") if ln.strip() and not ln.startswith("生成信息"))
    pos = re.sub(r"<lora:[^>]*>", "", pos)
    star = "Star_Rail" in desc
    seen = set()
    for t in split_tags(pos):
        stat[t] += 1
        norm = strip_w(t).replace("\\", "").lower().replace("_", "").replace(" ", "")
        if norm in CHARS and t not in seen:
            seen.add(t)
            (char_star if star else char_nos)[t] += 1

tags = [{"t": t, "n": n, "z": xlate.get(t, "")} for t, n in stat.most_common()]
chars = [{"t": t, "z": xlate.get(t, ""), "s": char_star[t], "o": char_nos[t]}
         for t in dict.fromkeys([*char_star, *char_nos])]
chars.sort(key=lambda c: -c["o"])
mx = max(r["n"] for r in tags)
n_star = sum(1 for r in rows if "Star_Rail" in (r["desc"] or ""))
payload = json.dumps({"uid": data["uid"], "tags": tags, "chars": chars,
                      "n": len(rows), "s": n_star, "o": len(rows) - n_star}, ensure_ascii=False)
title = f"pixiv 用户 {data['uid']} tag / 角色交互表"

page = """<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>__TITLE__</title><style>
body{font:14px/1.6 -apple-system,"Noto Sans CJK SC",sans-serif;margin:20px;background:#f7f7f8;color:#222}
#bar{position:sticky;top:0;background:#f7f7f8;padding:8px 0;display:flex;gap:10px;align-items:center;flex-wrap:wrap;z-index:2}
h1{font-size:18px;margin:4px 0 10px}
.tab{padding:6px 16px;border:1px solid #bbb;border-radius:20px;background:#fff;cursor:pointer;font-size:14px}
.tab.on{background:#4a90d9;color:#fff;border-color:#4a90d9}
input,select{padding:6px 10px;border:1px solid #bbb;border-radius:6px;font-size:14px}
input{width:260px} #cnt{color:#666;font-size:13px}
table{border-collapse:collapse;background:#fff;box-shadow:0 1px 3px rgba(0,0,0,.12);width:100%}
th{cursor:pointer;user-select:none;background:#eee;position:sticky;top:52px;text-align:left;padding:7px 10px}
th:hover{background:#ddd} td{padding:5px 10px;border-top:1px solid #eee}
tr:hover{background:#f0f6ff}.num{width:150px}
.cellbar{display:flex;align-items:center;gap:8px}.cellbar .bw{height:12px;background:#4a90d9;border-radius:2px;min-width:1px}
.cellbar .bw.o{background:#7bb261}.hl{background:#ffe89a}
</style></head><body>
<h1>__TITLE__</h1>
<div id="bar">
<span class="tab on" data-v="tags">tag 统计</span><span class="tab" data-v="chars">角色列表</span>
<select id="fmode" style="display:none"><option value="all">全部角色</option><option value="nos">没挂lora作品里的角色</option><option value="only">仅挂lora时用的角色</option></select>
<input id="q" placeholder="搜索，空格=AND，-开头=排除" autofocus>
<span id="cnt"></span></div>
<table id="tTags"><thead><tr><th data-k="t">tag ⇅</th><th data-k="n">次数 ⇅</th><th data-k="z">中文 ⇅</th></tr></thead><tbody></tbody></table>
<table id="tChars" style="display:none"><thead><tr><th data-k="t">角色 ⇅</th><th data-k="o">没挂lora件数 ⇅</th><th data-k="s">挂lora件数 ⇅</th><th data-k="z">中文 ⇅</th></tr></thead><tbody></tbody></table>
<script>
const D=__DATA__,MX=__MX__;let view='tags',sortK={tags:'n',chars:'o'},asc={tags:false,chars:false};
const q=document.getElementById('q'),cnt=document.getElementById('cnt'),fm=document.getElementById('fmode');
function esc(s){return s.replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function hl(s,ws){ws.forEach(w=>{if(w)s=s.replace(new RegExp('('+w.replace(/[.*+?^${}()|[\\]\\\\]/g,'\\\\$1')+')','gi'),'<span class="hl">$1</span>')});return s}
function rowsOf(){const raw=q.value.trim().toLowerCase();const inc=[],exc=[];raw.split(/\\s+/).forEach(w=>{w.startsWith('-')&&w.length>1?exc.push(w.slice(1)):inc.push(w)});
 let rs=(view==='tags'?D.tags:D.chars).filter(r=>{const f=r.t.toLowerCase()+' '+r.z;return inc.every(w=>f.includes(w))&&!exc.some(w=>f.includes(w))});
 if(view==='chars'&&fm.value==='nos')rs=rs.filter(r=>r.o>0);
 if(view==='chars'&&fm.value==='only')rs=rs.filter(r=>r.s>0&&r.o===0);
 const k=sortK[view],a=asc[view];rs.sort((x,y)=>{const p=x[k],n=y[k];return(p<n?-1:p>n?1:0)*(a?1:-1)});return{rs,inc}}
function render(){const{rs,inc}=rowsOf();
 document.getElementById('tTags').style.display=view==='tags'?'':'none';
 document.getElementById('tChars').style.display=view==='chars'?'':'none';
 fm.style.display=view==='chars'?'':'none';
 if(view==='tags')
  document.querySelector('#tTags tbody').innerHTML=rs.map(r=>`<tr><td>${hl(esc(r.t),inc)}</td><td class="num"><div class="cellbar"><div class="bw" style="width:${(r.n/MX*100).toFixed(1)}%"></div>${r.n}</div></td><td>${hl(esc(r.z),inc)}</td></tr>`).join('');
 else
  document.querySelector('#tChars tbody').innerHTML=rs.map(r=>`<tr><td>${hl(esc(r.t),inc)}</td><td><div class="cellbar"><div class="bw o" style="width:${r.o*10}px"></div>${r.o}</div></td><td><div class="cellbar"><div class="bw" style="width:${r.s*10}px"></div>${r.s}</div></td><td>${hl(esc(r.z),inc)}</td></tr>`).join('');
 cnt.textContent=rs.length+' / '+(view==='tags'?D.tags.length:D.chars.length)+' 条'}
q.addEventListener('input',render);fm.addEventListener('change',render);
document.querySelectorAll('.tab').forEach(t=>t.onclick=()=>{view=t.dataset.v;
 document.querySelectorAll('.tab').forEach(x=>x.classList.toggle('on',x===t));render()});
document.querySelectorAll('th').forEach(th=>th.onclick=()=>{const tb=th.closest('table').id==='tTags'?'tags':'chars',k=th.dataset.k;
 asc[tb]=sortK[tb]===k?!asc[tb]:(k==='t'||k==='z');sortK[tb]=k;render()});
render();
</script></body></html>""".replace("__TITLE__", html.escape(title)).replace("__DATA__", payload).replace("__MX__", str(mx))
open(out, "w").write(page)
print(f"tag {len(tags)} 类 / 角色 {len(chars)} 个（没挂lora出现的 {sum(1 for c in chars if c['o']>0)}）→ {out}")
