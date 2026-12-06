#!/usr/bin/env python3
"""审美评帧闸：视频抽帧 → qwen2.5vl 评 → 低分输出回炉反馈文案
用法: frame_review.py <video.mp4> [帧数=8] [端口=18095]
退出码 0=过关 / 3=低分需回炉（stdout 给回炉文案）
"""
import base64, json, subprocess, sys, tempfile, os, urllib.request

VIDEO, NFRAMES = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 8
PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 18095
PROMPT = """你是苛刻的动画艺术指导。评审这帧视频画面，严格打分：
1. visual_richness 视觉丰富度(0-10)：画面主体是否充实（角色/图形实体占屏），还是空洞背景+几个字？
2. motion_worthiness 动作感(0-10)：静态看能否感受到正在发生的动作/情节（角色姿态、运动趋势）？
3. text_ratio 文字占比(0-10)：文字面积占画面比例，10=满屏字。>6 即扣分项。
4. one_line: 一句话锐评（中文，直说问题，别客气）。
只输出 JSON: {"richness":n,"motion":n,"text":n,"critique":"..."}"""

def dur(path):
    out = subprocess.check_output(["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
                                   "-of", "csv=p=0", path], text=True).strip()
    return float(out)

def ask_vl(img_path):
    b64 = base64.b64encode(open(img_path, "rb").read()).decode()
    body = json.dumps({"messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
        {"type": "text", "text": PROMPT}]}], "max_tokens": 200, "temperature": 0.3}).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/chat/completions", body,
                                 {"Content-Type": "application/json"})
    txt = json.load(urllib.request.urlopen(req, timeout=300))["choices"][0]["message"]["content"]
    s, e = txt.find("{"), txt.rfind("}") + 1
    return json.loads(txt[s:e])

def main():
    d = dur(VIDEO)
    with tempfile.TemporaryDirectory() as td:
        step = max(d / (NFRAMES + 1), 1)
        scores, critiques = [], []
        for i in range(NFRAMES):
            ts = step * (i + 1)
            img = os.path.join(td, f"f{i}.jpg")
            subprocess.run(["ffmpeg", "-v", "quiet", "-ss", f"{ts:.1f}", "-i", VIDEO,
                            "-frames:v", "1", "-q:v", "4", img], check=True)
            r = ask_vl(img)
            scores.append(r); critiques.append(f"[{ts:.0f}s] R{r['richness']}/M{r['motion']}/T{r['text']} {r['critique']}")
            print(f"  帧{i+1}/{NFRAMES} @{ts:.0f}s rich={r['richness']} motion={r['motion']} text={r['text']}", flush=True)
    rich = sum(s["richness"] for s in scores) / len(scores)
    mot = sum(s["motion"] for s in scores) / len(scores)
    txt = sum(s["text"] for s in scores) / len(scores)
    verdict = rich >= 5.5 and mot >= 4.5 and txt <= 6
    print("\n".join(critiques))
    print(f"== 平均 rich={rich:.1f} motion={mot:.1f} text={txt:.1f} → {'PASS' if verdict else 'FAIL'}")
    if not verdict:
        worst = sorted(critiques, key=lambda c: int(c.split("R")[1].split("/")[0]))[:3]
        print("回炉反馈：" + "; ".join(worst))
        sys.exit(3)

if __name__ == "__main__":
    main()
