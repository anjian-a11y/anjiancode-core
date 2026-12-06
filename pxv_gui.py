#!/usr/bin/env python3
import os
# 星铁出图器：tag 勾选 + 手写 + 角色 + 张数 → comfy 出图（tkinter 原生窗口）
import json, os, re, sys, time, threading, subprocess, collections, tkinter as tk
from tkinter import ttk, messagebox
from PIL import Image, ImageTk

AI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AI)
OUT = os.path.expanduser("~/draws")

# ── 数据加载 ──
def split_tags(s):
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
    return flatten([t for t in out if t])

def flatten(tags):
    out = []
    for t in tags:
        while True:  # 剥整段包裹括号（嵌套也剥，仅当首(配对于末尾)）
            s = t.strip()
            if not (s.startswith("(") and s.endswith(")")):
                break
            depth, paired = 0, True
            for i, c in enumerate(s):
                if c == "\\":
                    continue
                if c == "(":
                    depth += 1
                elif c == ")":
                    depth -= 1
                    if depth == 0 and i != len(s) - 1:
                        paired = False; break
            if paired and depth == 0:
                t = s[1:-1]; continue
            break
        while t.startswith("(") and not t.startswith("\\("):   # 孤立(，不碰\(
            t = t[1:].lstrip()
        while t.endswith(")") and not t.endswith("\\)"):       # 孤立)，不碰\)
            t = t[:-1].rstrip()
        t = re.sub(r"\s*:[\d.]+\s*$", "", t).strip()       # :1.2 权重尾
        for p in t.split(","):                             # 摊平内部逗号
            if p.strip():
                out.append(p.strip())
    return out

xlate = {}
try:
    for line in open(os.path.expanduser("~/lrn/out/pxv_tag_xlate.jsonl")):
        if line.strip():
            d = json.loads(line)
            xlate[d["t"]] = d["zh"]
except FileNotFoundError:
    pass

stat = collections.Counter()
NEG_RE = re.compile(r"Negative prompt:\s*")
for line in open(os.path.join(AI, "..", "out", "pixiv_123402889_全量_简介.md.jsonl")):
    if not line.strip():
        continue
    r = json.loads(line)
    d = r["desc"] or ""
    m = NEG_RE.search(d)
    cm = re.search(r"(?:^|\n)((?:Steps|Denoising strength)[^\n]*)", d)
    pos = d[:m.start()] if m else (d[:cm.start()] if cm else d)
    pos = " ".join(ln for ln in pos.split("\n") if ln.strip() and not ln.startswith("生成信息"))
    pos = re.sub(r"<lora:[^>]*>", "", pos)
    for t in split_tags(pos):
        stat[t] += 1
TAGS = stat.most_common()

CHARS = [l.strip() for l in open(os.path.join(AI, "hsr_chars.txt")) if l.strip()]
cx = {}
try:
    cx = json.load(open(os.path.join(AI, "..", "out", "hsr_char_xlate.json")))
except FileNotFoundError:
    pass
db = {}
try:
    db = json.load(open(os.path.join(AI, "..", "out", "hsr_danbooru_counts.json")))
except FileNotFoundError:
    pass
def tier(n):
    return "强" if n >= 1000 else "中" if n >= 300 else "弱" if n > 0 else "无"

def esc_char(n):
    """danbooru 名 → A1111 写法：robin_(honkai:_star_rail) → robin \\(honkai: star rail\\)"""
    s = n.replace("_", " ")
    return s.replace("(", "\\(").replace(")", "\\)")

# ── UI ──
root = tk.Tk()
root.title("星铁出图器")
root.geometry("1150x720")
main = ttk.PanedWindow(root, orient="horizontal"); main.pack(fill="both", expand=True, padx=6, pady=6)

left = ttk.Frame(main); main.add(left, weight=1)
right = ttk.Frame(main); main.add(right, weight=1)

sel_tags = []          # 已选 tag 序列
sel_chars = []

# 左上：tag 库
lf1 = ttk.Labelframe(left, text="tag 库（双击加入）"); lf1.pack(fill="both", expand=True)
sf = ttk.Frame(lf1); sf.pack(fill="x")
tk.Label(sf, text="搜:").pack(side="left")
q = tk.StringVar()
qentry = ttk.Entry(sf, textvariable=q); qentry.pack(side="left", fill="x", expand=True)
tagbox = tk.Listbox(lf1, selectmode="extended", exportselection=False, font=("Noto Sans CJK SC", 10))
tagbox.pack(fill="both", expand=True)

def tag_rows():
    kw = q.get().strip().lower()
    rows = [(t, n) for t, n in TAGS if not kw or kw in t.lower() or kw in xlate.get(t, "").lower()]
    tagbox.delete(0, "end")
    for t, n in rows:
        zh = xlate.get(t, "")
        tagbox.insert("end", f"{t}  |  {zh}  |  ×{n}")
    return rows
cur_tags = tag_rows()
q.trace_add("write", lambda *a: globals().__setitem__("cur_tags", tag_rows()))

# 左下：角色
lf2 = ttk.Labelframe(left, text="角色（双击加入；档=danbooru 图量分档）"); lf2.pack(fill="both", expand=True)
cf = ttk.Frame(lf2); cf.pack(fill="x")
tk.Label(cf, text="搜:").pack(side="left")
cq = tk.StringVar()
centry = ttk.Entry(cf, textvariable=cq); centry.pack(side="left", fill="x", expand=True)
charbox = tk.Listbox(lf2, selectmode="extended", exportselection=False, font=("Noto Sans CJK SC", 10))
charbox.pack(fill="both", expand=True)

def char_rows():
    kw = cq.get().strip().lower().replace("_", "").replace(" ", "")
    rows = [c for c in CHARS if not kw or kw in c.replace("_", "") or kw in cx.get(c, "")]
    charbox.delete(0, "end")
    for c in rows:
        n = db.get(c, 0)
        zh = cx.get(c, "")
        charbox.insert("end", f"{zh or c}  |  {c}  |  {tier(n)}档 {n if n else ''}")
    return rows
cur_chars = char_rows()
cq.trace_add("write", lambda *a: globals().__setitem__("cur_chars", char_rows()))

# 左三：场景/姿势/构图（背景多样性：prompt 不写场景时模型默认虚化背景，seed 抖不动）
SCENE_TAGS = [
    # 场所
    ("classroom", "教室"), ("stadium", "体育场"), ("bedroom", "卧室"), ("kitchen", "厨房"),
    ("library", "图书馆"), ("rooftop", "天台"), ("infirmary", "保健室"), ("gym", "体育馆"),
    ("poolside", "泳池边"), ("beach", "沙滩"), ("forest", "森林"), ("city_street", "街道"),
    ("convenience_store", "便利店"), ("train_interior", "车厢内"), ("parking_garage", "停车场"), ("alley", "小巷"),
    # 物件
    ("desk", "书桌"), ("bed", "床"), ("lamppost", "路灯"), ("utility_pole", "电线杆"),
    ("blackboard", "黑板"), ("window", "窗"), ("fence", "栅栏"), ("mirror", "镜子"),
    ("bathtub", "浴缸"), ("locker", "储物柜"),
    # 姿势
    ("standing", "站"), ("sitting", "坐"), ("lying", "躺"), ("squatting", "蹲"),
    ("walking", "走"), ("running", "跑"), ("arms_up", "举手"), ("hand_on_hip", "叉腰"),
    ("leaning_forward", "前倾"), ("all_fours", "四肢着地"), ("kneeling", "跪"), ("legs_up", "抬腿"),
    # 构图/视角
    ("dutch_angle", "斜角"), ("from_behind", "背后"), ("from_above", "俯视"), ("from_below", "仰视"),
    ("upper_body", "上半身"), ("full_body", "全身"), ("cowboy_shot", "七分身"), ("close-up", "特写"),
    ("wide_shot", "远景"), ("pov", "主视角"),
]
lf3 = ttk.Labelframe(left, text="场景/姿势/构图（双击加入）"); lf3.pack(fill="both", expand=True)
scenebox = tk.Listbox(lf3, selectmode="extended", exportselection=False, font=("Noto Sans CJK SC", 10))
scenebox.pack(fill="both", expand=True)
for _en, _zh in SCENE_TAGS:
    scenebox.insert("end", f"{_en.replace('_', ' ')}  |  {_zh}")
def add_scenes():
    picks = [SCENE_TAGS[i][0].replace("_", " ") for i in scenebox.curselection()]
    if picks:
        _append(", ".join(picks))
scenebox.bind("<Double-Button-1>", lambda e: add_scenes())

# 右上：prompt
rrow = ttk.Frame(right); rrow.pack(fill="both", expand=True)
rf1 = ttk.Labelframe(rrow, text="prompt（可手写自由编辑）"); rf1.pack(side="left", fill="both", expand=True)

# 右下：LoRA tag 库（各家触发词/形态分支词，标注归属；双击加入 prompt；左边三栏太挤挪右侧）
LORA_TAGS = [
    ("tpolika", "[tpolika·anima家·触发]"),
    ("tpolika(swimsuit), official alternate hairstyle, very long hair, two side up", "[tpolika·泳装]"),
    ("black and white swimsuit", "[tpolika·泳装样式]"),
    ("extra eye, the right eye is ringed eyes with one on the upper face and one on the lower face", "[tpolika·死神眼]"),
    ("hood up, black hooded cloak, red ribbon", "[tpolika·斗篷]"),
    ("thin black serrated hairband, hair flower with red gemstone", "[tpolika·发饰]"),
    ("black-white-pink gothic dress, black bowtie", "[tpolika·常服]"),
    ("asymmetrical legwear, white thighhighs, black socks, black footwear with bow", "[tpolika·腿袜]"),
    ("teliboka, red eyes, twin drills, mole under eye", "[maikazi·触发]"),
    ("white swimsuit, frilled bikini, white hairband, low twintails", "[maikazi·泳装]"),
    ("Tebolika, Tebolika-Gothic", "[4in1·触发]"),
    ("(single facial mark:1.1), hair ornament, hair flower, black flower", "[tlipokaIL·特征]"),
    ("natsume anan", "[anan·触发]"),
]
lf4 = ttk.Labelframe(rrow, text="LoRA tag（双击加入）"); lf4.pack(side="right", fill="y")
lorabox = tk.Listbox(lf4, selectmode="extended", exportselection=False, font=("Noto Sans CJK SC", 10), width=46)
xs = ttk.Scrollbar(lf4, orient="horizontal", command=lorabox.xview)
lorabox.configure(xscrollcommand=xs.set)
lorabox.pack(fill="both", expand=True)
xs.pack(fill="x")
for _tag, _src in LORA_TAGS:
    lorabox.insert("end", f"{_src}  {_tag}")  # 归属标注放行首，超宽时 tag 尾部横滚、标注不丢
def add_lora_tags():
    picks = [LORA_TAGS[i][0] for i in lorabox.curselection()]
    if picks:
        _append(", ".join(picks))
lorabox.bind("<Double-Button-1>", lambda e: add_lora_tags())
pt = tk.Text(rf1, wrap="word", font=("Noto Sans CJK SC", 11))
pt.pack(fill="both", expand=True)
pt.insert("end", "artist:sho_(sho_lwlw), artist:wanke, artist:miyuki_(miyuki0529), "
           "very aesthetic, absurdres, best quality, amazing quality, 1girl, loli")

# 右下：控制
rf2 = ttk.Labelframe(right, text="生成"); rf2.pack(fill="x", pady=(6, 0))
g1 = ttk.Frame(rf2); g1.pack(fill="x", pady=2)
tk.Label(g1, text="线:").pack(side="left")
linev = tk.StringVar(value="anime")
ttk.Combobox(g1, textvariable=linev, values=["anime", "anima", "noob-eps"], state="readonly", width=8).pack(side="left", padx=(2, 12))
ttk.Button(g1, text="LoRA预览", command=lambda: show_previews()).pack(side="right")
tk.Label(g1, text="张数:").pack(side="left")
num = tk.IntVar(value=1)
ttk.Spinbox(g1, from_=1, to=20, textvariable=num, width=4).pack(side="left", padx=(2, 12))
tk.Label(g1, text="Seed(空=随机):").pack(side="left")
seedv = tk.StringVar()
ttk.Entry(g1, textvariable=seedv, width=12).pack(side="left", padx=(2, 0))
from comfy_gen import LORA_ALIAS
LORA_W = {"star": 0.8, "mixedalens": 0.8, "cunny": 0.3, "anan": 1.1}   # 风格三件套默认开；anan 1.1 压过底模（15 图弱卡）；其余角色卡默认 0.9 勾了才挂
LORA_TRIGGER = {"anan": "natsume anan",  # 1028：勾选自动插/移除触发词（15 图小集角色 LoRA，不带触发词=挂了不激活）
                "tpolika": "tpolika", "tpolika2": "tpolika",
                "maikazi": "teliboka, red eyes, twin drills, mole under eye",
                "yog4in1": "Tebolika, Tebolika-Gothic"}  # tlipokaIL 无触发词（特征 tag 流），勾了不注入
LORA_LINE = {"tpolika": "anima", "tpolika2": "anima",
             "maikazi": "noob-eps", "tlipokaIL": "noob-eps", "yog4in1": "noob-eps"}  # 勾选自动切血统对应底模线（后勾优先；星铁/风格系无映射不切）
lora_on = {a: tk.BooleanVar(value=(a == "cunny")) for a in LORA_ALIAS}  # 默认只开 cunny 风格，角色/风格卡按需勾
def on_lora_toggle(a):
    if lora_on[a].get():
        ln = LORA_LINE.get(a)
        if ln and linev.get() != ln:
            linev.set(ln)  # 血统联动：勾 anima/eps 家 LoRA 自动切对应底模线
    trig = LORA_TRIGGER.get(a)
    if not trig:
        return
    txt = pt.get("1.0", "end").rstrip("\n")
    if lora_on[a].get():
        if trig not in txt:
            pt.insert("1.0", trig + ", ")
    else:
        for pat in (trig + ", ", ", " + trig, trig):
            if pat in txt:
                txt = txt.replace(pat, "", 1)
                pt.delete("1.0", "end"); pt.insert("1.0", txt)
                break
g2 = ttk.Frame(rf2); g2.pack(fill="x", pady=2)
for a in LORA_ALIAS:
    ttk.Checkbutton(g2, text=f"{a} {LORA_W.get(a, 0.9)}", variable=lora_on[a],
                    command=lambda a=a: on_lora_toggle(a)).pack(side="left", padx=4)
g3 = ttk.Frame(rf2); g3.pack(fill="x", pady=2)
status = tk.StringVar(value="就绪")
tk.Label(g3, textvariable=status, foreground="#555").pack(side="left")
stop_flag = threading.Event()
def do_stop():
    stop_flag.set()
    try:
        import urllib.request
        req = urllib.request.Request("http://127.0.0.1:8188/interrupt", method="POST")
        urllib.request.urlopen(req, timeout=3)
    except Exception:
        pass
    status.set("停止中…")
stopbtn = ttk.Button(g3, text="停 止", command=do_stop, state="disabled"); stopbtn.pack(side="right", padx=6)
genbtn = ttk.Button(g3, text="生 成"); genbtn.pack(side="right")


def _append(s):
    cur = pt.get("1.0", "end-1c").rstrip().rstrip(",").rstrip()
    pt.delete("1.0", "end")
    pt.insert("end", (cur + ", " if cur else "") + s)

def add_tags():
    for i in tagbox.curselection():
        t = cur_tags[i][0]
        if t not in sel_tags:
            sel_tags.append(t)
            _append(t)
def add_chars():
    for i in charbox.curselection():
        c = cur_chars[i]
        if c not in sel_chars:
            sel_chars.append(c)
            _append(esc_char(c))

tagbox.bind("<Double-Button-1>", lambda e: add_tags())
charbox.bind("<Double-Button-1>", lambda e: add_chars())
ttk.Button(lf1, text="加入选中 tag", command=add_tags).pack(pady=2)
ttk.Button(lf2, text="加入选中角色", command=add_chars).pack(pady=2)
ttk.Button(lf3, text="加入选中场景", command=add_scenes).pack(pady=2)

def show_previews():
    """LoRA 形态预览窗：扫 ~/lrn/ai/lora_previews/<lora>/<形态>.png，数据驱动零配置。"""
    import glob
    top = tk.Toplevel(root)
    top.title("LoRA 形态预览")
    top.geometry("1100x820")
    cv = tk.Canvas(top, bg="#18181c", highlightthickness=0)
    sb = ttk.Scrollbar(top, orient="vertical", command=cv.yview)
    cv.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y"); cv.pack(side="left", fill="both", expand=True)
    inner = tk.Frame(cv, bg="#18181c")
    cv.create_window((0, 0), window=inner, anchor="nw")
    thumbs = []
    TH = 300
    for ldir in sorted(glob.glob(os.path.join(AI, "lora_previews", "*"))):
        pngs = sorted(glob.glob(os.path.join(ldir, "*.png")))
        if not pngs:
            continue
        lf = tk.LabelFrame(inner, text=os.path.basename(ldir), bg="#232328",
                           fg="#e6e6eb", padx=10, pady=10, labelanchor="nw")
        lf.pack(fill="x", padx=12, pady=10, anchor="w")
        for png in pngs:
            cell = tk.Frame(lf, bg="#232328"); cell.pack(side="left", padx=10)
            im = Image.open(png).convert("RGB"); im.thumbnail((TH, TH))
            ph = ImageTk.PhotoImage(im); thumbs.append(ph)
            tk.Label(cell, text=os.path.splitext(os.path.basename(png))[0],
                     bg="#232328", fg="#9aa0ab").pack()
            tk.Label(cell, image=ph, bg="#232328").pack()
    inner.update_idletasks()
    cv.configure(scrollregion=cv.bbox("all"))
    top.bind("<Button-4>", lambda e: cv.yview_scroll(-3, "units"))  # 绑 Toplevel：bindtags 链收子组件滚轮（canvas.bind 收不到 Label 上的事件）；只作用于本窗不劫持主窗
    top.bind("<Button-5>", lambda e: cv.yview_scroll(3, "units"))
    def _close():
        top.destroy()
    top._keep = thumbs  # PhotoImage 必须有窗口级引用，函数 return 后局部列表会被 GC → 图全灭（本坑实锤）
    top.protocol("WM_DELETE_WINDOW", _close)


def do_gen():
    prompt = pt.get("1.0", "end").strip().strip(",")
    if not prompt:
        messagebox.showwarning("空", "prompt 为空")
        return
    from comfy_gen import gen
    loras = [(LORA_ALIAS[a], LORA_W.get(a, 0.9)) for a in LORA_ALIAS if lora_on[a].get()]
    n = num.get()
    s0 = seedv.get().strip()
    slug = re.sub(r"[^\w-]+", "-", (sel_chars[0] if sel_chars else "draw"))[:24]
    run_dir = os.path.join(OUT, time.strftime("%m%d-%H%M%S_") + slug)
    genbtn.config(state="disabled")
    stop_flag.clear()
    stopbtn.config(state="normal")
    def worker():
        try:
            import random
            base = int(s0) if s0.isdigit() else random.randint(0, 2**31)
            for i in range(n):
                if stop_flag.is_set():
                    root.after(0, lambda i=i: status.set(f"已停止（完成 {i}/{n}）"))
                    return
                root.after(0, lambda i=i: status.set(f"生成 {i+1}/{n} …"))
                gen(prompt, line=linev.get(), loras=loras, seed=(base + i) if s0 else None, out_dir=run_dir, quiet=True)
            root.after(0, lambda: status.set(f"完成 → {run_dir}"))
            subprocess.Popen(["xdg-open", run_dir])
        except Exception as e:
            root.after(0, lambda e=e: status.set(f"失败: {e}"))
        finally:
            root.after(0, lambda: (genbtn.config(state="normal"), stopbtn.config(state="disabled")))
    threading.Thread(target=worker, daemon=True).start()

genbtn.config(command=do_gen)

if __name__ == "__main__":
    import sys, traceback
    def _log_exc(t, v, tb):
        with open(os.path.expanduser("~/draws/gui_crash.log"), "a") as f:
            f.write(time.strftime("\n== %F %T ==\n"))
            traceback.print_exception(t, v, tb, file=f)
    sys.excepthook = _log_exc
    threading.excepthook = lambda a: _log_exc(a.exc_type, a.exc_value, a.exc_traceback)
    root.mainloop()
