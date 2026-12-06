#!/usr/bin/env python3
# pixiv prompt 细分统计：pxv_prompt_stat.py <全量.json 路径>
# 产出（与 json 同目录）：作品配置表.md + tag统计.md
# 拆三段：正面 prompt（剥中文说明段/<lora:> 标记）/ 负面 / 配置串
# 一个逗号切段=一个 tag 类（精确匹配归一）；star lora = desc 含 Star_Rail
import json, re, sys, collections

src = sys.argv[1]
data = json.load(open(src))
rows = data["rows"]
base = src.rsplit(".", 1)[0].rsplit("_", 1)[0]  # pixiv_123402889

NEG_RE = re.compile(r"Negative prompt:\s*")
CFG_KEYS = r"(?:Steps|Sampler|Schedule type|CFG scale|Seed|Size|Model hash|Model|ENSD|Lora hashes|Emphasis|Version|Denoising strength|VAE)"
CFG_RE = re.compile(f'(?:^|, )({CFG_KEYS}) *: *("[^"]*"|[^,]*)')

stat = collections.Counter()
where = collections.defaultdict(list)
cfg_rows = []
n_star = 0

for r in rows:
    desc = r["desc"] or ""
    m = NEG_RE.search(desc)
    cfg_m = re.search(r"(?:^|\n)((?:Steps|Denoising strength)[^\n]*)", desc)  # 配置行整体
    cfg_line = cfg_m.group(1) if cfg_m else ""
    pos = desc[:m.start()] if m else (desc[:cfg_m.start()] if cfg_m else desc)
    # 剥中文说明段（生成信息…那行）与 <lora:> 标记
    pos_lines = [ln for ln in pos.split("\n") if ln.strip() and not ln.startswith("生成信息")]
    pos_txt = " ".join(pos_lines)
    pos_txt = re.sub(r"<lora:[^>]*>", "", pos_txt)
    star = "Star_Rail" in desc
    n_star += star
    tags = [t.strip() for t in pos_txt.split(",")]
    tags = [t for t in tags if t]
    cfg = dict(CFG_RE.findall(cfg_line))
    cfg_rows.append((r["id"], r["title"], star, cfg_line, cfg, tags))
    for t in tags:
        stat[t] += 1
        where[t].append(r["id"])

# ── 作品配置表 ──
with open(f"{base}_作品配置表.md", "w") as f:
    f.write(f"# pixiv 用户 {data['uid']} 作品配置表（共 {len(rows)} 件，star lora 挂 {n_star} / 没挂 {len(rows)-n_star}）\n\n")
    for iid, title, star, cfg_line, cfg, tags in cfg_rows:
        f.write(f"## {title}（{iid}）\n\n- star lora：{'挂' if star else '没挂'}\n")
        for k, v in cfg.items():
            f.write(f"- {k}: {v}\n")
        f.write(f"- 正面 tag（{len(tags)}）：{'，'.join(tags)}\n\n")

# ── tag 统计（集成汇总）──
with open(f"{base}_tag统计.md", "w") as f:
    f.write(f"# pixiv 用户 {data['uid']} 正面 prompt tag 统计\n\n共 {len(rows)} 件作品，拆出 {len(stat)} 个 tag 类\n\n")
    f.write("| tag | 次数 |\n|---|---|\n")
    for t, n in stat.most_common():
        f.write(f"| {t} | {n} |\n")
    f.write(f"\n## star lora 对账\n\n- 挂：{n_star} 件\n- 没挂：{len(rows)-n_star} 件\n- 合计：{len(rows)} 件\n")

print(f"{len(rows)} 件，{len(stat)} 个 tag 类，star lora 挂 {n_star} 件")
print("top10：", "; ".join(f"{t}×{n}" for t, n in stat.most_common(10)))
print(f"→ {base}_作品配置表.md + {base}_tag统计.md")
