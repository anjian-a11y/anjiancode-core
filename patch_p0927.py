#!/usr/bin/env python3
"""patch_p（0927 第五场 r39 实证）：SHELL_OK 白名单与盲注卡宣传的武器对齐。
实锤：模型听卡调 ~/lrn/ai/venv/bin/wafw00f 被拒「首词不在白名单」——卡教了、门没开，白教。
盲注卡（L7675-7683）宣传的武器：sqlmap✓ arjun✗ commix✗ wafw00f✗ hydra✗ hashcat✗ john✗。
另补：php（PHPGGC 反序列化生成器运行时）、jq/subfinder/httpx（侦察链）、unzip/tar（解包 release 件）。
全部为本地渗透工具，非远控/持久化原语，与现有 sqlmap 同风险级。"""
import os

P = os.path.expanduser("~/lrn/ai/attack.py")
src = open(P, encoding="utf-8").read()

a = '''            "for", "while",  # 补丁 69：批处理语法首词（for f in a b; do curl..; done）——首词检查本就不拦 ; 链后续命令，放行无增量风险（0009 场 r54 批量 grep 6 个 JS 被拒实证）'''
b = '''            "for", "while",  # 补丁 69：批处理语法首词（for f in a b; do curl..; done）——首词检查本就不拦 ; 链后续命令，放行无增量风险（0009 场 r54 批量 grep 6 个 JS 被拒实证）
            "arjun", "commix", "wafw00f", "hydra", "hashcat", "john",  # 0927 patch_p：盲注卡宣传的武器——r39 wafw00f 被拒实锤「卡教了门没开」
            "php", "jq", "subfinder", "httpx", "unzip", "tar",  # PHPGGC 运行时/JSON 管道/PD 侦察链/解包'''
assert src.count(a) == 1, f"anchor x{src.count(a)}"
src = src.replace(a, b)

open(P + ".new", "w", encoding="utf-8").write(src)
os.replace(P + ".new", P)
os.chmod(P, 0o444)
print("patch_p done: SHELL_OK +11 武器放行")
