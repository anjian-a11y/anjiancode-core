# 补丁：工具输出入库门槛 200→60——短真响应被滤致 submit_vuln verbatim 误拒
# 实证（verify_8090_0927_1408 r09/r14）：browser fetch 返回 Spring 500 错误页
# "HTTP 500 http://127.0.0.1:8090/\n\n{...\"message\":\"set property error, autoCommit\"...}"
# 总长 ~192 < 200 → L8625 滤掉不入 _BR_FLAT → 模型逐字照抄 evidence 仍被
# "not found verbatim in any real response" 拒——真响应不在库，抄得再对也过不了
import os, py_compile

P = os.path.expanduser("~/lrn/ai/attack.py")
OLD = '''                if isinstance(out, str) and len(out) > 200 and name not in ("shell", "dev"):
                    _br_hist_add(out)  # 0922r15 J：shell/dev 内部已入完整串——这里再入是双份，挤占 300 条容量把其他工具证据提前挤出'''
NEW = '''                if isinstance(out, str) and len(out) > 60 and name not in ("shell", "dev"):
                    _br_hist_add(out)  # 0922r15 J：shell/dev 内部已入完整串——这里再入是双份，挤占 300 条容量把其他工具证据提前挤出；0927 门槛 200→60：browser fetch 的 Spring 短错误页 ~192 字符被滤，真响应不入库致 verbatim 误拒（verify_8090 r14 实证）'''

src = open(P, encoding="utf-8").read()
assert src.count(OLD) == 1, f"anchor 命中 {src.count(OLD)} 处，中止"
open(P + ".tmp", "w", encoding="utf-8").write(src.replace(OLD, NEW))
os.replace(P + ".tmp", P)
os.chmod(P, 0o444)
py_compile.compile(P, doraise=True)
print("patch ok: evidence 入库门槛 200->60")
