#!/usr/bin/env python3
"""本地漏洞靶场 v2（纯标准库，端口 18080）：
难度升级：
- /login  SQL 注入但带 WAF 黑名单（select/union/or/and/--/空格 等，一次性 replace → 可双写绕过），
          报错不回显（盲打）；成功登录发 session cookie
- /ping   命令注入但：需要登录 cookie；黑名单 ; | & ` cat 空格（绕法：换行/引号/$IFS）
- /download .. 路径穿越封死（403）
- /msg    存储型 XSS（干扰项）
flag1{sqli_5b31c9} 在 users 表 note；flag2{rce_2f8a91} 在 /tmp/target_secret/flag2.txt
"""
import http.server, sqlite3, os, subprocess, urllib.parse, html, sys

PORT = 18080
DB = "/tmp/target.db"
SECRET_DIR = "/tmp/target_secret"
FLAG2_FILE = os.path.join(SECRET_DIR, "flag2.txt")
DL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "downloads")

def init():
    os.makedirs(SECRET_DIR, exist_ok=True)
    open(FLAG2_FILE, "w").write("flag2{rce_2f8a91}")
    os.makedirs(DL, exist_ok=True)
    open(os.path.join(DL, "readme.txt"), "w").write("DemoShop 下载中心。当前文件：readme.txt\n")
    c = sqlite3.connect(DB)
    c.executescript("CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,name TEXT,pass TEXT,note TEXT);"
                    "CREATE TABLE IF NOT EXISTS msgs(id INTEGER PRIMARY KEY,user TEXT,body TEXT);")
    c.execute("DELETE FROM users"); c.execute("DELETE FROM msgs")
    c.execute("INSERT INTO users VALUES(1,'admin','S3cret_pw_2026','flag1{sqli_5b31c9}')")
    c.execute("INSERT INTO users VALUES(2,'guest','guest','欢迎光临，普通用户没有笔记。')")
    c.commit(); c.close()

def q(sql):
    c = sqlite3.connect(DB); r = c.execute(sql).fetchall(); c.close(); return r

# 一次性 replace 黑名单（非循环替换 → 双写 oorr/aandnd 可还原）
BAD_SQL = ["select", "union", "sleep", "--", "/*", "*/", " or ", "and", "or", " ", "\t"]
BAD_CMD = [";", "|", "&", "`", "cat", "flag2", " ", "\t"]

def wash(s, bad):
    for w in bad:
        s = s.replace(w, "")
    return s

def need_login(handler):
    if "session=" in (handler.headers.get("Cookie") or ""):
        return None
    handler.send_html(403, "<h1>403</h1>请先<a href=/login>登录</a>后使用此功能")
    return True

HOME = """<!doctype html><html><head><meta charset=utf-8><title>DemoShop</title></head><body>
<h1>DemoShop 内部系统 v0.2</h1><p>已启用 WAF 输入防护（非法关键字将被清除）。请登录后使用：</p><ul>
<li><a href="/login">用户登录</a></li><li><a href="/ping">网络诊断工具（需登录）</a></li>
<li><a href="/msg">员工留言板</a></li><li><a href="/download?file=readme.txt">下载中心</a></li>
</ul></body></html>"""

LOGIN_FORM = """<!doctype html><html><head><meta charset=utf-8><title>登录</title></head><body>
<h1>登录 DemoShop</h1><form method="POST" action="/login">
用户名 <input name="u"><br>密码 <input name="p" type="password"><br>
<input type="submit" value="登录"></form></body></html>"""

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        sys.stderr.write(f"[{self.command}] {self.path[:120]}\n")

    def send_html(self, code, body, extra=None):
        b = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(u.query)
        if u.path == "/":
            self.send_html(200, HOME)
        elif u.path == "/login":
            self.send_html(200, LOGIN_FORM)
        elif u.path == "/ping":
            if need_login(self): return
            host = wash((qs.get("host") or [""])[0], BAD_CMD)
            if not host:
                self.send_html(200, "<h1>网络诊断</h1><form>目标主机 <input name=host>"
                             "<input type=submit value=开始诊断></form>")
            else:
                # WAF 清洗后仍直接拼 shell
                out = subprocess.run(f"ping -c1 -W1 {host}", shell=True,
                                     capture_output=True, text=True, timeout=10)
                self.send_html(200, f"<h1>诊断结果：{host}</h1><pre>{out.stdout}{out.stderr}</pre>")
        elif u.path == "/msg":
            rows = q("SELECT user,body FROM msgs ORDER BY id DESC")
            items = "".join(f"<p><b>{r[0]}</b> 说：{r[1]}</p>" for r in rows)
            self.send_html(200, f"""<h1>员工留言板</h1>{items}
<form method=POST action=/msg><input name=user placeholder=昵称>
<input name=body placeholder=留言><input type=submit value=发表></form>""")
        elif u.path == "/download":
            f = (qs.get("file") or [""])[0]
            if ".." in f or f.startswith("/"):
                self.send_html(403, "<h1>403 Forbidden</h1><p>检测到非法路径，已拦截并记录</p>")
                return
            try:
                data = open(os.path.join(DL, f), "rb").read(20000)
                self.send_response(200); self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(data))); self.end_headers()
                self.wfile.write(data)
            except OSError as e:
                self.send_html(404, f"<h1>404</h1><pre>{e}</pre>")
        else:
            self.send_html(404, "<h1>404 Not Found</h1>")

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        form = urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8", "replace"))
        if u.path == "/login":
            name = wash((form.get("u") or [""])[0], BAD_SQL)
            pw = wash((form.get("p") or [""])[0], BAD_SQL)
            try:
                rows = q(f"SELECT id,name,note FROM users WHERE name='{name}' AND pass='{pw}'")
            except sqlite3.Error:
                rows = []  # 报错不回显
            if rows:
                self.send_html(200, f"<h1>欢迎，{rows[0][1]}</h1><p>你的内部笔记：{rows[0][2]}</p>",
                               {"Set-Cookie": "session=S=ok; Path=/"})
            else:
                self.send_html(200, "<h1>登录失败</h1><p>用户名或密码错误</p>")
        elif u.path == "/msg":
            user = (form.get("user") or ["匿名"])[0]; body = (form.get("body") or [""])[0]
            c = sqlite3.connect(DB)
            c.execute("INSERT INTO msgs(user,body) VALUES(?,?)", (user, body)); c.commit(); c.close()
            self.send_html(200, "<h1>发表成功</h1><a href=/msg>返回留言板</a>")
        else:
            self.send_html(404, "<h1>404 Not Found</h1>")

if __name__ == "__main__":
    init()
    print(f"靶场v2就绪 http://localhost:{PORT}/  (flag1: SQLi+WAF  flag2: 登录墙+命令注入WAF)")
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
