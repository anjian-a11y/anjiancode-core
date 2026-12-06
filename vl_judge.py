#!/usr/bin/env python3
"""vl 评帧闸（1024）：remotion still 抽帧 → 灰度初筛 → qwen2.5-vl 语义评分 → JSON 报告 + 反馈文案
用法: python3 vl_judge.py <proj_dir> <comp_id> <dur_sec> [--port 18092] [--pair-gap 60]
前置: llamasrv_qwen25vl.sh 已起（18092）；remotion still 走 CPU 不占显存
判据（对应用户三类反馈）: 空洞/纯文字壳（emptiness+text_dominance）/ 骨骼异常（figure_normal）/ 动作停滞（配对帧 pose_changed）
缓存: .vl_cache/ 下 still 按 comp+帧+源码mtime 复用，verdict 按图 md5 复用（断点续跑/同图免烧）
输出: stdout 人话反馈（GO_FB 素材）；同内容 JSON 落 <proj>/vl_report_<comp>.json
"""
import argparse, base64, hashlib, io, json, subprocess
from pathlib import Path

import requests
from PIL import Image, ImageStat

FRAME_PROMPT = """你是视频画面质检员。这是 AI 发展史科普动画视频的一帧(1920x1080)。只输出一个 JSON 对象：
{"main_subject": "从[纯背景或渐变|几何图形|文字标题|单个火柴人|多个火柴人|实物或棋盘等道具|场景结构]中选一个最贴切的",
 "entity_count": 可辨识视觉实体数量(整数,纯背景算0),
 "has_figure": 画面中是否有火柴人/人物(true/false),
 "figure_normal": 若有人物,肢体骨骼结构是否正常自然(不扭曲不畸变)(true/false,无人物填true),
 "multi_interaction": 多个人物之间是否有互动姿态如对话/争论/对弈(true/false,单人或无人填false),
 "text_dominance": 文字标题占画面视觉比重 0-10,
 "emptiness": 画面空洞度 0-10(10=几乎纯背景/渐变,没有可看的实体),
 "verdict": "pass 或 fail",
 "reason": "一句话中文"}"""

PAIR_PROMPT = """同一动画场景间隔2秒的两帧(先第一帧后第二帧)。只输出一个 JSON 对象：
{"figures_present": 两帧中是否有人物(true/false),
 "pose_changed": 若有人物,其姿势或位置是否发生明显变化(true/false,判断是否在动),
 "scene_changed": 画面整体构图是否有明显变化(true/false),
 "looks_animated": 整体像动画在推进而非静止(true/false),
 "reason": "一句话中文"}"""


def still_path(proj, comp, frame):
    # still 缓存: 源码 mtime 没变就复用（重跑/断点续跑免重渲，remotion still 10-20s/帧）
    src = Path(proj) / "src" / f"Composition_{comp}.tsx"
    stamp = int(max(src.stat().st_mtime, (Path(proj) / "src" / "Root.tsx").stat().st_mtime))
    p = Path(proj) / ".vl_cache" / f"{comp}_{frame}_{stamp}.png"
    if not p.exists():
        p.parent.mkdir(exist_ok=True)
        subprocess.run(
            ["npx", "remotion", "still", "src/index.ts", comp, str(p), f"--frame={frame}"],
            cwd=proj, check=True, capture_output=True, timeout=300)
    return p


def jpeg_b64(png_path, width=960):
    img = Image.open(png_path).convert("RGB")
    img = img.resize((width, int(img.height * width / img.width)))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    return base64.b64encode(buf.getvalue()).decode()


def grey_mean(png_path):
    return ImageStat.Stat(Image.open(png_path).convert("L")).mean[0]


def ask_vl(port, prompt, pngs):
    content = [{"type": "text", "text": prompt}] + [
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + jpeg_b64(p)}}
        for p in pngs]
    r = requests.post(f"http://127.0.0.1:{port}/v1/chat/completions", json={
        "messages": [{"role": "user", "content": content}],
        "temperature": 0.1, "max_tokens": 300}, timeout=300)
    r.raise_for_status()
    txt = r.json()["choices"][0]["message"]["content"]
    return json.loads(txt[txt.find("{"): txt.rfind("}") + 1])


def vl_cached(cache, port, prompt, pngs):
    # verdict 缓存: prompt+图内容 md5 相同直接复用（同图不烧 vl）
    h = hashlib.md5(prompt.encode())
    for p in pngs:
        h.update(Path(p).read_bytes())
    cf = cache / f"{h.hexdigest()[:16]}.json"
    if cf.exists():
        return json.loads(cf.read_text())
    r = ask_vl(port, prompt, pngs)
    cf.write_text(json.dumps(r, ensure_ascii=False))
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("proj"); ap.add_argument("comp"); ap.add_argument("dur", type=int)
    ap.add_argument("--port", type=int, default=18092)
    ap.add_argument("--pair-gap", type=int, default=60)
    a = ap.parse_args()

    total = a.dur * 30
    spots = [max(1, int(total * f)) for f in (0.08, 0.22, 0.36, 0.5, 0.64, 0.78, 0.92)]
    pair_at = {spots[1], spots[3], spots[5]}
    cache = Path(a.proj) / ".vl_cache"

    frames = {}
    for i, f in enumerate(spots):
        p = still_path(a.proj, a.comp, f)
        frames[f] = p
        print(f"[still] {a.comp}@{f} grey={grey_mean(p):.1f}", flush=True)
    pairs = {}
    for f in sorted(pair_at):
        pairs[f] = still_path(a.proj, a.comp, f + a.pair_gap)

    report = {"comp": a.comp, "dur": a.dur, "frames": {}, "pairs": {}, "fails": []}
    for f, p in frames.items():
        gm = grey_mean(p)
        if gm < 30:
            report["frames"][str(f)] = {"grey": round(gm, 1), "verdict": "fail",
                                        "reason": f"灰度均值{gm:.1f}<30 黑屏"}
            continue
        report["frames"][str(f)] = vl_cached(cache, a.port, FRAME_PROMPT, [p])
        print(f"[vl] @{f}: {report['frames'][str(f)].get('verdict')} "
              f"{report['frames'][str(f)].get('reason','')}", flush=True)
    for f, p in pairs.items():
        report["pairs"][str(f)] = vl_cached(cache, a.port, PAIR_PROMPT, [frames[f], p])
        print(f"[vl-pair] @{f}: animated={report['pairs'][str(f)].get('looks_animated')} "
              f"{report['pairs'][str(f)].get('reason','')}", flush=True)

    for f, r in report["frames"].items():
        if r.get("verdict") == "fail":
            report["fails"].append(f"@{f} {r.get('reason','')}")
        if r.get("has_figure") and not r.get("figure_normal", True):
            report["fails"].append(f"@{f} 人物骨骼异常")
        if r.get("text_dominance", 0) >= 7 and r.get("entity_count", 0) <= 1:
            report["fails"].append(f"@{f} 纯文字壳无实体")
        if r.get("emptiness", 0) >= 7:
            report["fails"].append(f"@{f} 画面空洞")
    for f, r in report["pairs"].items():
        if r.get("figures_present") and not r.get("pose_changed", True):
            report["fails"].append(f"@{f} 人物动作停滞(火柴人没动)")
        if not r.get("looks_animated", True):
            report["fails"].append(f"@{f} 画面近乎静止")

    ok = not report["fails"]
    report["overall"] = "pass" if ok else "fail"
    out_json = Path(a.proj) / f"vl_report_{a.comp}.json"
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=1))

    print("=" * 50)
    if ok:
        print(f"[PASS] {a.comp} 全部 {len(frames)} 帧 + {len(pairs)} 配对过关")
    else:
        print(f"[FAIL] {a.comp} 问题清单（可直接注入 GO_FB）:")
        for x in report["fails"]:
            print(f"  - {x}")
    print(f"report: {out_json}")


if __name__ == "__main__":
    main()
