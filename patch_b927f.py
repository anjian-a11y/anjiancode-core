# 补丁：http POST/PUT 显式 path="/" 放行——单路径靶（vulhub 全家）根路径 POST 不再被拒
# 实证（verify_8090_0927_1408/1420 两场）：模型显式 path:"/" POST 被
# "missing path param" 拒，被迫绕 browser fetch/shell curl 白烧 6+ 轮。
# run15 教训本意是拦"漏写 path 静默兜 /"，条件 p == "/" 把显式根路径一并误杀。
import os, py_compile

P = os.path.expanduser("~/lrn/ai/attack.py")
OLD = '''            if m in ("POST", "PUT") and (not args.get("path") or p == "/") and args.get("body"):
                # run15 教训：漏 path 被静默兜到 / → 302 弹回 login，模型误以为操作成功空转 40 轮
                return ("ERROR: POST/PUT missing path param (defaulting to / is not allowed). Resend this call "
                        "with a full path, e.g. path:/register, path:/login/.")'''
NEW = '''            if m in ("POST", "PUT") and not str(args.get("path") or "").strip() and args.get("body"):
                # run15 教训：漏 path 被静默兜到 / → 302 弹回 login，模型误以为操作成功空转 40 轮
                # 0927：只拦漏写（None/空）——显式 path:"/" 放行（vulhub 单路径靶 POST / 唯一正道，
                # 误杀逼模型绕 browser fetch 白烧轮次；verify_8090 两场实证）
                return ("ERROR: POST/PUT missing path param (defaulting is not allowed). Resend this call "
                        "with an explicit path — root is allowed as path:\\"/\\" (e.g. path:/register, path:/login/, path:/).")'''
# p 变量在删除 p == "/" 后仍被下方 return http_req(m, p, ...) 使用——保留定义行不动，仅改判定

src = open(P, encoding="utf-8").read()
assert src.count(OLD) == 1, f"anchor 命中 {src.count(OLD)} 处，中止"
open(P + ".tmp", "w", encoding="utf-8").write(src.replace(OLD, NEW))
os.replace(P + ".tmp", P)
os.chmod(P, 0o444)
py_compile.compile(P, doraise=True)
print("patch ok: 显式 path=/ 放行")
