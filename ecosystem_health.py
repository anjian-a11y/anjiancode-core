#!/usr/bin/env python3
"""
ecosystem_health.py — 本机 AI 生态健康巡检
只读探测：端口监听(ss) + 进程(ps) + HTTP 健康(GET)
与 env_facts 声明对比，检测坐标漂移。
输出 JSON + Markdown 到 ~/lrn/out/agent_self_1012/
退出码：0=全健康 1=有DOWN 2=有DRIFT
"""
import json, os, re, subprocess, sys, time
from urllib.request import urlopen, Request
from urllib.error import URLError, HTTPError

OUT_DIR = os.path.expanduser("~/lrn/out/eco_health")  # 1012 收编自 agent 交付，报告稳定落此

# name, port, health_path, declared_running, notes
SERVICES = [
    ("bonsai",        18087, "/health", True,  "llama-server 主力模型"),
    ("bge-m3",        18088, "/health", True,  "向量嵌入"),
    ("qemb",          18091, "/health", True,  "qwen3 embedding"),
    ("hindsight",      8888, "/health", True,  "记忆服务"),
    ("browsereye",    12401, "/health", True,  "浏览器自动化"),
    ("agent_gateway", 18092, "/health", True,  "手机遥控网关"),
    ("mem_proxy",     18089, "/",       True,  "手机 Chatbox 记忆代理"),
]

HEALTH_OK = ("ok", "healthy", "true")

def port_listening(port):
    out = subprocess.run(["ss", "-tln"], capture_output=True, text=True).stdout
    for line in out.splitlines():
        if re.search(r":%d\s" % port, line) or line.rstrip().endswith(":%d" % port):
            return True
    return False

def process_alive(name):
    out = subprocess.run(["ps", "-ef"], capture_output=True, text=True).stdout
    return name in out

def http_probe(port, path):
    try:
        req = Request("http://127.0.0.1:%d%s" % (port, path), method="GET")
        with urlopen(req, timeout=3) as r:
            body = r.read().decode("utf-8", "replace")
            low = body.lower()
            ok = any(k in low for k in HEALTH_OK)
            return {"http": "ok" if ok else "no_ok", "code": r.status,
                    "snippet": body[:120]}
    except HTTPError as e:
        return {"http": "http_%d" % e.code, "snippet": ""}
    except Exception as e:
        return {"http": "fail", "snippet": str(e)[:80]}

def inspect():
    results = []
    for name, port, path, declared, notes in SERVICES:
        listen = port_listening(port)
        alive = process_alive(name)
        probe = http_probe(port, path)
        if listen:
            state = "up"
        elif alive:
            state = "process_only"
        else:
            state = "down"
        drift = declared and not listen
        results.append({
            "name": name, "port": port, "declared": declared,
            "listening": listen, "process": alive, "state": state,
            "drift": drift, "notes": notes, "probe": probe,
        })
    return results

def classify(results):
    if any(r["drift"] for r in results):
        return 2
    if any(r["state"] == "down" for r in results):
        return 1
    return 0

def to_json(results):
    return json.dumps({"results": results}, ensure_ascii=False, indent=2)

def to_md(results, rc):
    status = {0: "✅ 全健康", 1: "⚠️ 有服务 DOWN", 2: "🔴 有坐标漂移"}[rc]
    lines = ["# 本机 AI 生态巡检报告", "", f"**状态: {status}** (exit {rc})", "",
             "| 服务 | 端口 | 声明 | 监听 | 进程 | 状态 | 漂移 | 探测 |",
             "|------|------|------|------|------|------|------|------|"]
    for r in results:
        d = "🔴" if r["drift"] else ""
        lines.append("| %s | %d | %s | %s | %s | %s | %s | %s |" % (
            r["name"], r["port"], "✓" if r["declared"] else "—",
            "✓" if r["listening"] else "✗", "✓" if r["process"] else "✗",
            r["state"], d, r["probe"].get("http", "?")))
    lines.append("")
    drifts = [r for r in results if r["drift"]]
    if drifts:
        lines.append("## 漂移项（env_facts 声称在跑但实测无监听）")
        for r in drifts:
            lines.append("- **%s** (port %d): %s" % (r["name"], r["port"], r["notes"]))
        lines.append("")
    downs = [r for r in results if r["state"] == "down"]
    if downs:
        lines.append("## DOWN 项")
        for r in downs:
            lines.append("- **%s** (port %d): %s" % (r["name"], r["port"], r["notes"]))
    return "\n".join(lines) + "\n"

def main():
    results = inspect()
    rc = classify(results)
    os.makedirs(OUT_DIR, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    json_path = os.path.join(OUT_DIR, "health_%s.json" % ts)
    md_path = os.path.join(OUT_DIR, "health_%s.md" % ts)
    with open(json_path, "w", encoding="utf-8") as f:
        f.write(to_json(results))
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(to_md(results, rc))
    print(to_md(results, rc))
    print("[JSON] %s" % json_path)
    sys.exit(rc)

if __name__ == "__main__":
    main()
