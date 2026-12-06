# 补丁：oob 进 _KEEP_TOOLS 保底白名单
# 实证：run/tool_stats.json oob {runs:51, uses:0} → 补丁40零调用摘除死循环
# （摘→模型看不见→零调用→永摘）；48/58 工具同陷。oob 公网带外通道不可替代
# （shell 自建 listener 只能绑宿主 127.x，靶在 docker 容器内 127.x≠宿主，回调永不达）
import os, py_compile

P = os.path.expanduser("~/lrn/ai/attack.py")
OLD = '_KEEP_TOOLS = {"http", "browser", "shell", "jsmap", "deob", "secret_scan", "search_docs", "submit_vuln", "submit_loot", "recall"}'
NEW = '_KEEP_TOOLS = {"http", "browser", "shell", "jsmap", "deob", "secret_scan", "search_docs", "submit_vuln", "submit_loot", "recall", "oob"}  # 0927：oob 保底——51场0用全因被摘后模型看不见（工具黑洞），且 docker 靶回调只有公网 oob 通道可达'

src = open(P, encoding="utf-8").read()
assert src.count(OLD) == 1, f"anchor 命中 {src.count(OLD)} 处，中止"
open(P + ".tmp", "w", encoding="utf-8").write(src.replace(OLD, NEW))
os.replace(P + ".tmp", P)
os.chmod(P, 0o444)
py_compile.compile(P, doraise=True)
print("patch ok: oob -> _KEEP_TOOLS")
