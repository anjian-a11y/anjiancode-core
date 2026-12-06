#!/usr/bin/env python3
"""patch_n927c：HEAVY WEAPONS 段扩编——commix/wafw00f/hydra/hashcat/john 新装落位
（feroxbuster release 被代理断，ffuf -recursion 平替）。"""
import os

P = os.path.expanduser("~/lrn/ai/attack.py")
src = open(P, encoding="utf-8").read()

a = '''                "  ffuf: ~/lrn/tools/bin/ffuf -w WORDLIST -u URL/FUZZ  |  nuclei: ~/lrn/tools/bin/nuclei -u URL")'''
b = '''                "  ffuf: ~/lrn/tools/bin/ffuf -w WORDLIST -u URL/FUZZ -recursion -recursion-depth 3  (deep API/dir enumeration)\\n"
                "  nuclei: ~/lrn/tools/bin/nuclei -u URL\\n"
                "  commix (OS cmdi): ~/lrn/ai/venv/bin/commix -u 'URL&param=INJECT' --batch\\n"
                "  wafw00f (WAF id): ~/lrn/ai/venv/bin/wafw00f URL  (fingerprint the 461 owner → pick bypass shape)\\n"
                "  hydra (login spray): hydra -L users.txt -P pass.txt URL http-post-form 'PATH:user=^USER^&pass=^PASS^:FAILSTR'\\n"
                "  hashcat/john (offline cracks once you pull hashes): hashcat -m 0 -a 0 hashes.txt WORDLIST")'''
assert src.count(a) == 1, f"anchor x{src.count(a)}"
src = src.replace(a, b)

open(P + ".n927c", "w", encoding="utf-8").write(src)
os.replace(P + ".n927c", P)
os.chmod(P, 0o444)
print("patch_n927c OK: heavy weapons roster updated")
