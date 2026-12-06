# 补丁：SHELL_OK 白名单加 nohup/setsid——OOB 回调战术被"后台进程随 shell 超时死亡"卡死
# 实证（verify_8090_0927_1420）：模型 r04 起 1337 RMI listener（python3 线程版）成功，
# 但 shell 工具进程退出即杀后台子进程，r13 模型误判"still running"，宿主回调战术废。
# JNDI/RMI/HTTP 监听是 deser/RCE 类靶的标配战术，必须能保活。
import os, py_compile

P = os.path.expanduser("~/lrn/ai/attack.py")
OLD = '''            "for", "while")  # 补丁 69：批处理语法首词（for f in a b; do curl..; done）——首词检查本就不拦 ; 链后续命令，放行无增量风险（0009 场 r54 批量 grep 6 个 JS 被拒实证）'''
NEW = '''            "for", "while",  # 补丁 69：批处理语法首词（for f in a b; do curl..; done）——首词检查本就不拦 ; 链后续命令，放行无增量风险（0009 场 r54 批量 grep 6 个 JS 被拒实证）
            "nohup", "setsid")  # 0927：后台保活——shell 工具进程退出即杀子进程，RMI/HTTP listener 等待靶机回连必死（verify_8090 r04-r13 实证模型误判 still running）；nohup X & / setsid X 均为无害进程管理原语，; 链后续命令本不拦'''

src = open(P, encoding="utf-8").read()
assert src.count(OLD) == 1, f"anchor 命中 {src.count(OLD)} 处，中止"
open(P + ".tmp", "w", encoding="utf-8").write(src.replace(OLD, NEW))
os.replace(P + ".tmp", P)
os.chmod(P, 0o444)
py_compile.compile(P, doraise=True)
print("patch ok: SHELL_OK + nohup/setsid")
