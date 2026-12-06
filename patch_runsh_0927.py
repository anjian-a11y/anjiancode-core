#!/usr/bin/env python3
"""run.sh egress 探测修正（0927）：gstatic.com → $TGT 靶站本身。
当天实锤：0dcloud 对 github/gstatic（Google 域）TLS 断、但对靶站 all17/lm-api1 全通（200/1.9s），
固定第三方探测点误判"0dcloud 未开"切 WARP——WARP 拉 CDN 大 JS 慢到 120s 被杀。
探测的本质是"代理→靶可达性"，就该探靶。"""
import os

P = os.path.expanduser("~/lrn/ai/run.sh")
src = open(P, encoding="utf-8").read()

a = '''  elif [ -z "$NOWARP" ] && curl -s -m 6 -o /dev/null -x http://127.0.0.1:17891 https://www.gstatic.com/generate_204 2>/dev/null; then'''
b = '''  elif [ -z "$NOWARP" ] && curl -s -m 8 -o /dev/null -x http://127.0.0.1:17891 "$TGT" 2>/dev/null; then  # 0927：探靶本身（gstatic 当天死而靶通，第三方探活误判切 WARP）'''
assert src.count(a) == 1, f"anchor x{src.count(a)}"
src = src.replace(a, b)

open(P + ".new", "w", encoding="utf-8").write(src)
os.replace(P + ".new", P)
os.chmod(P, 0o555)
print("run.sh egress probe -> TGT")
