#!/usr/bin/env python3
# 漫画流水线：剧本 jsonl → ComfyUI 分镜出图 → PIL 气泡台词 → 拼版成页
# 用法：comic.py 剧本.jsonl            全链（已有分镜图自动跳过）
#       comic.py 剧本.jsonl --render   只叠字+拼版（改台词重渲不用重出图）
#       comic.py 剧本.jsonl --regen 2  强制重出第2格
import json, os, sys, time, subprocess, math
from PIL import Image, ImageDraw, ImageFont

FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
OUT_ROOT = os.path.expanduser("~/draws")

def load_script(path):
    meta, panels = {}, []
    for ln in open(path, encoding="utf-8"):
        ln = ln.strip()
        if not ln:
            continue
        d = json.loads(ln)
        (panels if "meta" not in d else [d]).append(d)
        if "meta" in d:
            meta = d["meta"]
    return meta, panels

def panel_prompt(meta, p):
    base = meta.get("base", "")
    chars = meta.get("chars", {})
    ctags = ", ".join(chars[c] for c in p.get("chars", []) if c in chars)
    return ", ".join(x for x in (base, ctags, p.get("tags", "")) if x)

# ── 出图：复用 comfy_gen，每格固定名 NN.png 断点续跑 ──
def gen_panels(meta, panels, work, regen=None):
    from comfy_gen import gen, LORA_ALIAS
    loras = [(LORA_ALIAS[a], s) for a, s in
             (("star", 0.8), ("mixedalens", 0.8), ("cunny", 0.3)) if meta.get("lora", {}).get(a, True)]
    s0 = meta.get("seed")
    pd = os.path.join(work, "panels"); os.makedirs(pd, exist_ok=True)
    for i, p in enumerate(panels, 1):
        dst = os.path.join(pd, f"{i:02d}.png")
        if os.path.exists(dst) and regen != i:
            continue
        tmp = os.path.join(pd, f".tmp{i}")
        os.makedirs(tmp, exist_ok=True)
        print(f"[{i}/{len(panels)}] 出图 …", flush=True)
        gen(panel_prompt(meta, p), loras=loras, quiet=True, out_dir=tmp,
            seed=(s0 + i) if s0 is not None else None)
        f = [x for x in os.listdir(tmp) if x.endswith(".png")][0]
        os.replace(os.path.join(tmp, f), dst)
        os.rmdir(tmp)

# ── 气泡：CJK 逐字换行 + 自适应字号 + 尾巴指向画面中心 ──
POS = {"tl": (0.06, 0.05), "tr": (0.94, 0.05), "bl": (0.06, 0.95), "br": (0.94, 0.95),
       "t": (0.5, 0.05), "b": (0.5, 0.95)}  # (x,y) 锚点：x=气泡水平锚（0左1右0.5中），y=0顶排 1底排

def wrap_cjk(text, font, max_w, d):
    lines, cur = [], ""
    for ch in text:
        if ch == "\n":
            lines.append(cur); cur = ""; continue
        if d.textlength(cur + ch, font=font) <= max_w:
            cur += ch
        else:
            lines.append(cur); cur = ch
    lines.append(cur)
    return lines

def measure(text, W):
    d = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    size = max(30, W // 22)
    while size >= 24:
        font = ImageFont.truetype(FONT, size)
        lines = wrap_cjk(text, font, W * 0.42, d)
        if max(d.textlength(l, font=font) for l in lines) <= W * 0.42:
            break
        size -= 2
    lh = int(size * 1.35); pad = int(size * 0.55)
    tw = max(d.textlength(l, font=font) for l in lines)
    return int(tw) + pad * 2, lh * len(lines) + pad * 2, pad, size, font, lines, lh

def bubble_at(img, text, pos, y_off=0, narr=False):
    """y_off: 该 pos 侧已堆叠高度（相对锚边）；返回该侧新增占高"""
    d = ImageDraw.Draw(img)
    W, H = img.size
    bw, bh, pad, size, font, lines, lh = measure(text, W)
    ax, _ = POS.get(pos, POS["tl"])
    bottom = POS.get(pos, POS["tl"])[1] > 0.5
    x0 = int(W * ax) if ax < 0.5 else int(W * ax) - bw if ax > 0.5 else (W - bw) // 2
    y0 = int(H * 0.05) + y_off if not bottom else int(H * 0.95) - bh - y_off
    box = (x0, y0, x0 + bw, y0 + bh)
    bw_line = max(3, size // 10)
    cx, cy = W / 2, H / 2
    if narr:  # 旁白：直角浅灰框无尾巴
        d.rectangle(box, fill=(245, 245, 245, 235), outline=(90, 90, 90), width=bw_line)
    else:     # 对话：圆角白泡+尾巴；尾巴从气泡靠画面中心一侧边中点向中心伸出
        ex, ey = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        L, wd = size * 2.4, size * 0.95
        if abs(cx - ex) >= abs(cy - ey):   # 从竖边出
            sx = x0 if cx < ex else x0 + bw; sy = (y0 + y0 + bh) / 2
        else:                              # 从横边出
            sx = (x0 + x0 + bw) / 2; sy = y0 if cy < ey else y0 + bh
        vx, vy = cx - sx, cy - sy
        n = math.hypot(vx, vy); vx, vy = vx / n, vy / n
        nx, ny = -vy, vx                   # 垂直方向
        tri = [(sx + vx * L, sy + vy * L), (sx + nx * wd, sy + ny * wd), (sx - nx * wd, sy - ny * wd)]
        d.polygon(tri, fill=(255, 255, 255), outline=(0, 0, 0))
        d.rounded_rectangle(box, radius=int(bh * 0.28), fill=(255, 255, 255), outline=(0, 0, 0), width=bw_line)
    ty_ = y0 + pad
    for l in lines:
        d.text((x0 + pad, ty_), l, font=font, fill=(20, 20, 20))
        ty_ += lh
    return bh + int(size * 0.5)   # 返回该侧新增占高

def annotate(src, p, dst):
    img = Image.open(src).convert("RGB")
    used = {}
    for ln in p.get("lines", []):
        pos = ln.get("pos", "tl")
        narr = ln.get("who") == "narr"
        used[pos] = bubble_at(img, ln["text"], pos, used.get(pos, 0), narr)
    if p.get("caption"):
        d = ImageDraw.Draw(img)
        f = ImageFont.truetype(FONT, max(22, img.width // 36))
        t = p["caption"]; tw = d.textlength(t, font=f); pad = 10
        x0 = (img.width - tw) / 2
        d.rectangle((x0 - pad, img.height * 0.955, x0 + tw + pad, img.height * 0.995), fill=(255, 255, 255))
        d.text((x0, img.height * 0.958), t, font=f, fill=(60, 60, 60))
    img.save(dst)

# ── 拼版：per_page 网格，黑框白缝，左→右 ──
def layout(work, meta):
    per = meta.get("per_page", 4)
    cols = 2 if per >= 4 else 1
    cell_w = 512
    pdir = os.path.join(work, "bubbles")
    files = sorted(f for f in os.listdir(pdir) if f.endswith(".png"))
    imgs = [Image.open(os.path.join(pdir, f)) for f in files]
    gutter, margin, border = 22, 28, 4
    cw, ch = cell_w, int(cell_w / imgs[0].width * imgs[0].height)
    pages = []
    for pg in range(math.ceil(len(imgs) / per)):
        chunk = imgs[pg * per:(pg + 1) * per]
        rows = math.ceil(len(chunk) / cols)
        W = margin * 2 + cw * cols + gutter * (cols - 1)
        H = margin * 2 + ch * rows + gutter * (rows - 1)
        page = Image.new("RGB", (W, H), (250, 250, 250))
        for i, im in enumerate(chunk):
            r, c = divmod(i, cols)
            im2 = im.resize((cw, ch))
            x = margin + c * (cw + gutter); y = margin + r * (ch + gutter)
            page.paste(im2, (x, y))
            ImageDraw.Draw(page).rectangle((x - border // 2, y - border // 2, x + cw + border // 2, y + ch + border // 2),
                                           outline=(20, 20, 20), width=border)
        fp = os.path.join(work, f"page_{pg + 1}.png")
        page.save(fp); pages.append(fp)
    return pages

def main():
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    if not args:
        raise SystemExit(__doc__)
    script = args[0]
    flags = [a for a in sys.argv[1:] if a.startswith("-")]
    regen = int(sys.argv[sys.argv.index("--regen") + 1]) if "--regen" in sys.argv else None
    meta, panels = load_script(script)
    if not panels:
        raise SystemExit("剧本没有分镜行")
    global OUT_ROOT
    if "--out" in sys.argv:
        OUT_ROOT = sys.argv[sys.argv.index("--out") + 1]
    if "--render" in flags:   # 复用最新 work 目录（改台词重渲不重出图）
        cands = sorted(d for d in os.listdir(OUT_ROOT) if d.startswith("comic-"))
        if not cands:
            raise SystemExit("没有可复用的 comic-* 目录，先跑一次全链")
        work = os.path.join(OUT_ROOT, cands[-1])
    else:
        work = os.path.join(OUT_ROOT, time.strftime("comic-%m%d-%H%M%S"))
    os.makedirs(os.path.join(work, "panels"), exist_ok=True)
    os.makedirs(os.path.join(work, "bubbles"), exist_ok=True)
    if "--render" not in flags:
        gen_panels(meta, panels, work, regen)
    for i, p in enumerate(panels, 1):
        src = os.path.join(work, "panels", f"{i:02d}.png")
        dst = os.path.join(work, "bubbles", f"{i:02d}.png")
        if os.path.exists(src):
            annotate(src, p, dst)   # 干净图 → 成品图，--render 重跑不叠厚
    pages = layout(work, meta)
    print("页：", *pages)
    subprocess.Popen(["xdg-open", work], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

if __name__ == "__main__":
    main()
