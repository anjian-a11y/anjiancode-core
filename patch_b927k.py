import os

P = os.path.expanduser("~/lrn/ai/attack.py")
s = open(P, encoding="utf-8").read()

# 0927 patch_k：xxe 入 submit_vuln 白名单（18090 场 r06 被拒实证：type='xxe' 不在白名单，
# 模型烧一轮自纠成 lfi）。5 处同步：OpenAI 声明 / _VULN_TYPES 元组 / llama 语法 / classes 提示 / _harm_grade P1 组
subs = [
    # 1. OpenAI tools 声明 description
    ("type: sqli/xss/rce/lfi/ssrf/auth/idor/info/csrf/deser/other; endpoint: the path;",
     "type: sqli/xss/rce/lfi/xxe/ssrf/auth/idor/info/csrf/deser/other; endpoint: the path;"),
    # 2. 白名单元组（L2153 Allowed: join 动态生成自动跟随）
    ('_VULN_TYPES = ("sqli", "xss", "rce", "lfi", "ssrf", "auth", "idor", "info", "csrf", "deser", "other")',
     '_VULN_TYPES = ("sqli", "xss", "rce", "lfi", "xxe", "ssrf", "auth", "idor", "info", "csrf", "deser", "other")'),
    # 3. llama gbnf 语法声明
    ("type is one of sqli,xss,rce,lfi,ssrf,auth,idor,info,csrf,deser,other; endpoint is the path;",
     "type is one of sqli,xss,rce,lfi,xxe,ssrf,auth,idor,info,csrf,deser,other; endpoint is the path;"),
    # 4. 收尾令 classes 列表
    ("(classes: sqli,xss,rce,lfi,ssrf,auth,idor,info,csrf,deser,other)",
     "(classes: sqli,xss,rce,lfi,xxe,ssrf,auth,idor,info,csrf,deser,other)"),
    # 5. _harm_grade：文件读取面 P1（对齐 lfi）
    ('if vt in ("sqli", "idor", "lfi", "info", "deser"):',
     'if vt in ("sqli", "idor", "lfi", "xxe", "info", "deser"):  # 0927 patch_k: xxe 文件读取面定 P1 对齐 lfi'),
]
for a, b in subs:
    assert s.count(a) == 1, f"anchor count={s.count(a)} != 1: {a[:70]}"
    s = s.replace(a, b)

open(P + ".new", "w", encoding="utf-8").write(s)
os.replace(P + ".new", P)
print(f"patched {len(subs)} anchors, xxe fully whitelisted")
