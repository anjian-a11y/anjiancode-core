#!/usr/bin/env python3
"""黑板成果收割桥：蜂窝 blackboard.jsonl 的 VERIFIED 情报 → intel.json + 同靶单点断点 intel 注入。
解决知识孤岛：蜂窝兵的战果单点兵 resume 后直接继承。幂等可重跑。"""
import json, re, sys, glob, os

RUN = os.path.expanduser("~/lrn/ai/run")
URL_RE = re.compile(r'https?://[^\s\'"<>)\]]+')

def harvest(swarm_dir):
    bb = os.path.join(swarm_dir, "blackboard.jsonl")
    if not os.path.exists(bb):
        print("无黑板:", bb); return
    msgs = []
    for line in open(bb):
        try:
            msgs.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    facts, eps, creds = [], set(), set()
    for m in msgs:
        text = str(m.get("text", "")).strip()
        if not text:
            continue
        frm = m.get("from", "?")
        kind = m.get("kind", "")
        # 值得进 facts 的：已验证情报/关键消息（跳过 KIA/系统噪音）
        if "killed by signal" in text or kind in ("kia", "sys"):
            continue
        is_verified = "VERIFIED" in text or "verified" in text
        is_signal = re.search(r'ss\s*=\s*md5|salt=|bypass|admin|session|cookie|token|SQL|注入|rce|ssrf|upload', text, re.I)
        if is_verified or (is_signal and len(text) > 40):
            facts.append(f"[{frm}] {text[:200]}")
        for u in URL_RE.findall(text):
            if "target" in u or "all17" in u or "127.0.0.1" not in u:
                eps.add(u.rstrip(".,;"))
        for c in re.findall(r'\b(?:PHPSESSID|session\w*|token\w*)[=:]\s*[\w\-]{16,}', text):
            creds.add(c)
    facts = list(dict.fromkeys(facts))[-40:]  # 保序去重，attack.py facts 上限 40
    out = {"eps": sorted(eps), "creds": sorted(creds), "facts": facts}
    # 1) 写蜂窝 intel.json
    ip = os.path.join(swarm_dir, "intel.json")
    old = {}
    if os.path.exists(ip):
        try:
            old = json.load(open(ip))
        except json.JSONDecodeError:
            pass
    merged = {"eps": sorted(set(old.get("eps", [])) | set(out["eps"])),
              "creds": sorted(set(old.get("creds", [])) | set(out["creds"])),
              "facts": list(dict.fromkeys(old.get("facts", []) + facts))[-40:]}
    tmp = ip + ".tmp"
    json.dump(merged, open(tmp, "w"), ensure_ascii=False, indent=1)
    os.replace(tmp, ip)
    print(f"[{os.path.basename(swarm_dir)}] 黑板{len(msgs)}条 → facts{len(merged['facts'])} eps{len(merged['eps'])} creds{len(merged['creds'])} 已写 intel.json")
    return merged

def inject_sessions(host_key, intel):
    """同靶单点断点注入 intel（resume 后单点继承蜂窝成果）"""
    host_dot = host_key.replace("_", ".")
    n = 0
    for p in glob.glob(f"{RUN}/sess_*.json"):
        try:
            d = json.load(open(p))
        except json.JSONDecodeError:
            continue
        first = str((d.get("messages") or [{}])[0].get("content", ""))
        if host_dot not in first.replace(":", "."):
            continue
        cur = d.get("intel") or {}
        d["intel"] = {"eps": sorted(set(cur.get("eps", [])) | set(intel["eps"])),
                      "creds": sorted(set(cur.get("creds", [])) | set(intel["creds"])),
                      "facts": list(dict.fromkeys(cur.get("facts", []) + intel["facts"]))[-40:]}
        tmp = p + ".tmp"
        json.dump(d, open(tmp, "w"), ensure_ascii=False)
        os.replace(tmp, p)
        n += 1
    print(f"  ↳ 注入单点断点 {n} 个（resume 即继承蜂窝成果）")

if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "swarm_all17_example_com"
    sd = target if os.path.isdir(target) else os.path.join(RUN, target)
    intel = harvest(sd)
    if intel:
        inject_sessions(os.path.basename(sd.rstrip("/")).removeprefix("swarm_"), intel)
