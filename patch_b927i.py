# 补丁：跨场学习闭环——收场时已证实漏洞自动追进 brief_靶.md
# 缺口实证：8090 三场复打，每场都重新发现 fastjson/@type；brief 是手写的，战果不回流。
# 闭环：_VULNS 非空即在 brief 尾部维护 "## PROVEN FINDINGS" 段（段级替换幂等），
# run.sh 见 brief 存在即跳过自动生成——下次开局模型直接吃上场已验证 payload。
P = os.path.expanduser("~/lrn/ai/attack.py")

OLD = '''def _death_log_path():'''
NEW = '''def _update_brief_with_findings():
    """0927 跨场学习闭环：已证实漏洞自动追进 brief——下次同靶开局即带战果。
    brief 是 run.sh 键控入口（存在即跳过自动生成），此处只做段级替换幂等追加。"""
    if not _VULNS:
        return
    h = re.sub(r"[^A-Za-z0-9_.-]+", "_", TARGET.split("//")[-1])
    p = os.path.join(_RUN_DIR, f"brief_{h}.md")
    MARK = "## PROVEN FINDINGS from previous runs (auto)"
    old = open(p, encoding="utf-8").read() if os.path.exists(p) else ""
    body = old.split("\\n" + MARK)[0].rstrip() + "\\n\\n" + MARK + " — reuse these verbatim payloads FIRST:\\n"
    for (vt, ep), v in sorted(_VULNS.items(), key=lambda kv: kv[1].get("grade", "P9")):
        body += (f"- [{v.get('grade', 'P?')}] {vt} @ {ep} — payload: {v.get('payload', '')[:200]}"
                 f" — evidence: {v.get('evidence', '')[:160]}\\n")
    open(p, "w", encoding="utf-8").write(body)
    print(f"  [brief-loop] {len(_VULNS)} 条已证实战果追进 {os.path.basename(p)}", flush=True)

def _death_log_path():'''

OLD2 = '''        print(f"战报已存: {p}", flush=True)'''
NEW2 = '''        print(f"战报已存: {p}", flush=True)
        _update_brief_with_findings()  # 0927 闭环：战果回流 brief，下场开局即带'''

import os, py_compile
src = open(P, encoding="utf-8").read()
assert src.count(OLD) == 1, f"anchor1 命中 {src.count(OLD)} 处，中止"
assert src.count(OLD2) == 1, f"anchor2 命中 {src.count(OLD2)} 处，中止"
src = src.replace(OLD, NEW).replace(OLD2, NEW2)
open(P + ".tmp", "w", encoding="utf-8").write(src)
os.replace(P + ".tmp", P)
os.chmod(P, 0o444)
py_compile.compile(P, doraise=True)
print("patch ok: brief 战果回流闭环")
