# 修正：brief 回流文件名归一化对齐 run.sh——点号也要换下划线
# 冒烟暴露：字符类 [^A-Za-z0-9_.-] 保留点 → brief_127.0.0.1_8090.md；
# run.sh BNAME 规则 sed 's|[:/.]|_|g' → brief_127_0_0_1_8090.md，跨程序断链。
P = os.path.expanduser("~/lrn/ai/attack.py")
OLD = '''    h = re.sub(r"[^A-Za-z0-9_.-]+", "_", TARGET.split("//")[-1])
    p = os.path.join(_RUN_DIR, f"brief_{h}.md")'''
NEW = '''    h = re.sub(r"[^A-Za-z0-9_-]+", "_", TARGET.split("//")[-1])  # 对齐 run.sh BNAME：点也换下划线（brief 是 attack.py 写、run.sh 读，跨程序必须同名）
    p = os.path.join(_RUN_DIR, f"brief_{h}.md")'''

import os, py_compile
src = open(P, encoding="utf-8").read()
assert src.count(OLD) == 1, f"anchor 命中 {src.count(OLD)} 处，中止"
open(P + ".tmp", "w", encoding="utf-8").write(src.replace(OLD, NEW))
os.replace(P + ".tmp", P)
os.chmod(P, 0o444)
py_compile.compile(P, doraise=True)
print("patch ok: brief 回流命名对齐 run.sh")
