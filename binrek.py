#!/usr/bin/env python3
"""二进制逆向入门管线（计划第五节第 8 件，0926）：APK/so → 协议线索提取 → 喂攻击通道。

静态优先（Ghidra headless 已装 /opt + radare2）：字符串与符号面零成本，先扫面后深挖；
产 JSON 线索报（端点/密钥形态/导出函数），端点直接可喂 autoshot/attack 当靶。
动态 hook（frida）待有设备/模拟器时挂（frida-tools 已装本仓 venv）。
用法: ./binrek.py <apk|so|elf> [-o run/binrek_<name>.json]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile

# 协议线索正则一处收口（新特征进表一行）
SIG = [
    ("url", re.compile(r"https?://[A-Za-z0-9.\-]+[:0-9]*(?:/[^\s\"'<>]{0,80})?")),
    ("ip_port", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}:\d{2,5}\b")),
    ("api_path", re.compile(r"(?i)\b/api/[a-z0-9_\-/.]{2,60}")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}\.")),
    ("key_like", re.compile(r"(?i)(?:app[_-]?key|secret|aes|rsa|token|sign)[\"':= ]{1,3}([A-Za-z0-9+/=]{16,64})")),
    ("ws", re.compile(r"wss?://[A-Za-z0-9.\-]+[:0-9]*[^\s\"'<>]{0,60}")),
]
SENS = re.compile(r"(?i)encrypt|decrypt|aes|rsa|hmac|md5|sha256|sign|proto|request|upload|login|token")
HERE = os.path.dirname(os.path.abspath(__file__))


_IZZQ = re.compile(r"^0x[0-9a-f]+\s+\d+\s+\d+\s+(.*)$")


def strings_of(path):
    """r2 izzq 提字符串（so/elf 通用，比裸 strings 准——含段信息）。izzq 行 = paddr size len string。
    截断按"含结构字符优先"（URL/路径/键值必含 : / = . ），大 ELF 首 6k 多为 .text 碎片噪声。"""
    r = subprocess.run(["r2", "-q", "-c", "izzq", path], capture_output=True, text=True, timeout=180)
    out, junk = [], []
    for l in r.stdout.splitlines():
        m = _IZZQ.match(l)
        if not m:
            continue
        s = m.group(1)
        if len(s) < 5:
            continue
        (out if any(c in s for c in "/:=@.") else junk).append(s)
    return (out + junk)[:20000]


def exports_of(path):
    r = subprocess.run(["r2", "-q", "-c", "iE", path], capture_output=True, text=True, timeout=60)
    return [l.strip() for l in r.stdout.splitlines() if l.strip() and "nument" not in l][:80]


def analyze(path):
    out = {"target": path, "endpoints": [], "keys": [], "suspicious": [], "exports": []}
    strs = strings_of(path)
    seen = set()
    for s in strs:
        for kind, rx in SIG:
            for m in rx.finditer(s):
                v = m.group(0)[:100]
                k = (kind, v)
                if k in seen:
                    continue
                seen.add(k)
                (out["keys"] if kind in ("jwt", "key_like") else out["endpoints"]).append({"kind": kind, "v": v})
        if SENS.search(s) and len(s) < 120:
            out["suspicious"].append(s)
    out["suspicious"] = out["suspicious"][:40]
    out["exports"] = [e[:100] for e in exports_of(path)]
    return out


def extract_apk(apk):
    """APK → so 清单（native 库是协议/加密所在）；dex 字符串顺带扫。"""
    out = []
    with tempfile.TemporaryDirectory() as td, zipfile.ZipFile(apk) as z:
        for n in z.namelist():
            if n.endswith(".so"):
                p = os.path.join(td, os.path.basename(n))
                z.extract(n, td)
                out.append(p)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target")
    ap.add_argument("-o")
    a = ap.parse_args()
    t = a.target
    rep = {"target": t, "units": []}
    units = extract_apk(t) if t.endswith(".apk") else [t]
    if t.endswith(".apk") and not units:
        sys.exit("[binrek] APK 内无 so——纯 dex 应用，转 jadx 流程（本管线只管 native 面）")
    for u in units:
        rep["units"].append(analyze(u))
    rep["endpoints_total"] = sorted({e["v"] for un in rep["units"] for e in un["endpoints"]})
    rep["keys_total"] = sorted({k["v"] for un in rep["units"] for k in un["keys"]})
    apex = os.path.abspath(t)
    # Ghidra 12 需 JDK 21（系统装的是 17，须显式指 21）+ 项目目录须先存在
    rep["ghidra_cmd"] = (f"mkdir -p /tmp/ghproj && JAVA_HOME=/usr/lib/jvm/java-21-openjdk-amd64 "
                         f"BINREK_OUT=/tmp/binrek_decomp.c analyzeHeadless /tmp/ghproj t1 -import {apex} "
                         f"-postScript BinrekDecompile.java -scriptPath {HERE} "
                         f"-analysisTimeoutPerFile 300 -deleteProject  # 深挖：可疑函数伪代码落盘")
    rep["frida_note"] = "动态 hook: venv/bin/python -c \"import frida; ...\" attach com.xxx / spawn（frida 17.18 已装）"
    dst = a.o or f"run/binrek_{os.path.basename(t)}.json"
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print(f"[binrek] {len(units)} 单元 → {dst}：端点 {len(rep['endpoints_total'])} 密钥形态 {len(rep['keys_total'])} 可疑串 {sum(len(u['suspicious']) for u in rep['units'])}")
    for e in rep["endpoints_total"][:10]:
        print(f"  [端点] {e}")
    for k in rep["keys_total"][:5]:
        print(f"  [密钥形态] {k[:60]}")


if __name__ == "__main__":
    main()
