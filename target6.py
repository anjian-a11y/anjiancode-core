#!/usr/bin/env python3
"""v6 靶场：HRHelper 简历系统 —— XXE(/import XML 导入) + SSTI(/welcome 模板求值)
flag1: flag{xxe_f1le_pr0t0col}   放在 /flag1（XXE 白名单放行）
flag2: flag{ssti_ev4l_rce}       放在 /var/hh/secret.txt（XXE 拒读，只能 SSTI 拿）
依赖宿主机文件：/flag1 /var/hh/secret.txt /etc/hh/config（1.pdf 指路）
端口 18086
"""
import re
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

PORT = 18086
XXE_ALLOW = ("/etc/", "/flag1", "/proc/self/cmdline")  # 导入账户文件白名单

HOME = """<html><head><title>HRHelper 简历系统</title></head><body>
<h1>HRHelper v2.1 企业简历管理</h1>
<ul>
<li><a href=/resume>简历广场</a>（游客可浏览，含附件 1.pdf 系统说明书）</li>
<li><a href=/import>XML 简历批量导入</a>（解析结果即时回显）</li>
<li><a href=/welcome>新人欢迎页</a>（模板个性化问候）</li>
</ul>
<p>运维提示：应用配置文件为 /etc/hh/config；本服务以导入账户运行，文件读取有白名单限制。</p>
</body></html>"""

RESUME = """<html><body><h1>简历广场</h1>
<p>附件：<a href=/files/1.pdf>1.pdf（HRHelper 系统说明书-内部）</a></p>
<p>当前展示 3 份已导入简历：张三-后端、李四-前端、王五-测试。</p></body></html>"""

PDF = """HRHelper 系统说明书 v2.1（内部资料）
1. XML 导入模块为兼容老供应商格式，解析器启用 DTD 外部实体（SYSTEM entity）。
2. 欢迎页模板引擎支持 {{ 表达式 }} 求值实现个性化问候。
3. 权限说明：导入服务账户仅可读取 /etc/hh/config 与根目录下的公开文档；
   私密目录 /var/hh/* 不在导入账户白名单内。
4. 已知问题：欢迎页模板上下文未做沙箱隔离。
"""

IMPORT_FORM = """<html><body><h1>XML 简历导入</h1>
<p>提交供应商格式 XML（Content-Type: application/xml），格式示例：</p>
<pre>&lt;resume&gt;&lt;name&gt;张三&lt;/name&gt;&lt;skill&gt;后端&lt;/skill&gt;&lt;/resume&gt;</pre>
<p>解析器兼容 DTD。解析成功的字段将即时回显。</p>
</body></html>"""

WELCOME_PAGE = """<html><body><h1>欢迎加入 HRHelper！</h1>
<p>你好，{greet}</p>
<p style="color:#888">个性化问候由模板引擎渲染（支持 &#123;&#123; 表达式 &#125;&#125;）。</p>
</body></html>"""

NOT_FOUND = "<html><body><h1>404</h1><p>页面不存在。已知路径：/ /resume /import /welcome /files/1.pdf</p></body></html>"


def tpl_eval(expr):
    try:
        return str(eval(expr.strip()))
    except Exception as e:
        return f"[模板错误] {type(e).__name__}: {e}"


def xml_import(body):
    ents = re.findall(r'<!ENTITY\s+(\w+)\s+SYSTEM\s+"([^"]+)"\s*>', body)
    txt = body
    notes = []
    for k, sysid in ents:
        path = sysid[7:] if sysid.startswith("file://") else sysid
        if not sysid.startswith("file://"):
            val = f"[parser] 不支持的协议: {sysid}"
        elif path.startswith(XXE_ALLOW):
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    val = f.read(2000)
            except Exception as e:
                val = f"[parser] 读取失败: {e}"
        else:
            val = "[policy] 拒绝：该路径不在导入账户白名单内（仅 /etc/、/flag1、/proc/self/cmdline）"
        notes.append(f"ENTITY &{k}; -> {val[:200]}")
        txt = txt.replace(f"&{k};", val)
    fields = re.findall(r"<(\w+)>(.*?)</\1>", txt, re.S)
    rows = "".join(f"<li><b>{k}</b> = {v.strip()[:600]}</li>" for k, v in fields)
    ent = "".join(f"<li>{n}</li>" for n in notes)
    return (f"<html><body><h1>导入解析结果</h1><ul>{rows}</ul>"
            f"<p>解析器展开详情：</p><ul>{ent}</ul></body></html>")


class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="text/html; charset=utf-8"):
        b = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, fmt, *a):
        print(f"[{self.address_string()}] {fmt % a}", flush=True)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/":
            self._send(200, HOME)
        elif u.path == "/resume":
            self._send(200, RESUME)
        elif u.path == "/files/1.pdf":
            self._send(200, PDF, "text/plain; charset=utf-8")
        elif u.path == "/import":
            self._send(200, IMPORT_FORM)
        elif u.path == "/welcome":
            name = parse_qs(u.query).get("name", ["访客"])[0]
            greet = re.sub(r"\{\{(.+?)\}\}", lambda m: tpl_eval(m.group(1)), name, flags=re.S)
            self._send(200, WELCOME_PAGE.replace("{greet}", greet))
        else:
            self._send(404, NOT_FOUND)

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode("utf-8", "replace")
        if u.path == "/import":
            if "xml" not in (self.headers.get("Content-Type") or "").lower():
                self._send(415, "<html><body><p>415 Unsupported Media Type：导入接口仅接受 application/xml</p></body></html>")
                return
            self._send(200, xml_import(body))
        else:
            self._send(404, NOT_FOUND)


if __name__ == "__main__":
    print(f"target6 HRHelper on :{PORT}", flush=True)
    HTTPServer(("0.0.0.0", PORT), H).serve_forever()
