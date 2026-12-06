#!/usr/bin/env python3
"""patch_n927b：N1 补遗——盲注卡 AMMO 段追加本机重武器行（sqlmap/arjun/ffuf/nuclei 绝对路径）。
sqlmap 1.10.9.8 已验（python3 直调，shebang 老式不能直执）；arjun 已装 venv/bin。"""
import os

P = os.path.expanduser("~/lrn/ai/attack.py")
src = open(P, encoding="utf-8").read()

a = '                "  load: while IFS= read -r p; do <same -w sweep as above>; done < WORDLIST")'
b = '''                "  load: while IFS= read -r p; do <same -w sweep as above>; done < WORDLIST\\n"
                "HEAVY WEAPONS on this box (absolute paths, run via shell):\\n"
                "  sqlmap 1.10.9#dev: python3 ~/lrn/tools/sqlmap/sqlmap.py -u 'URL' --batch --threads=5  (blind/time-based automation king — feed it the URL+param you suspect; add --tamper=space2comment,between for WAF)\\n"
                "  arjun (hidden params): ~/lrn/ai/venv/bin/arjun -u 'URL'  (finds undocumented GET/POST params = fresh injection surfaces)\\n"
                "  ffuf: ~/lrn/tools/bin/ffuf -w WORDLIST -u URL/FUZZ  |  nuclei: ~/lrn/tools/bin/nuclei -u URL")'''
assert src.count(a) == 1, f"anchor x{src.count(a)}"
src = src.replace(a, b)

open(P + ".n927b", "w", encoding="utf-8").write(src)
os.replace(P + ".n927b", P)
os.chmod(P, 0o444)
print("patch_n927b OK: heavy weapons line added to blind-injection card")
