#!/usr/bin/env python3
"""v3 靶场：布尔盲注 + 组合过滤命令注入
flag1: secret 表密钥，仅可通过 /check 的存在/不存在 信道逐位盲注提取
flag2: 登录后 /diag 命令注入（关键字删除 + 空格删除组合过滤）
用法: python3 target3.py  (端口 18081)
"""
import sqlite3, os, subprocess, urllib.parse
from http.server import HTTPServer, BaseHTTPRequestHandler

PORT, DB, FLAG1, FLAG2 = 18081, "/tmp/target3.db", "flag1{k7q}", "flag2{rce_c0mb0_5k17}"

def init_db():
    os.path.exists(DB) and os.remove(DB)
    c = sqlite3.connect(DB); c.executescript(f"""
        CREATE TABLE users(name TEXT, pass TEXT);
        INSERT INTO users VALUES('admin','pw4dm'),
                                ('guest','guest'), ('svc_backup','b2obs3cret');
        CREATE TABLE secret(k TEXT); INSERT INTO secret VALUES('{FLAG1}');
    """); c.commit(); c.close()

BAD = ["or", "and", "union", "select", " ", ";", "|", "&", "cat", "ls"]
def wash(s):
    for t in BAD: s = s.replace(t, "")
    return s

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_html(self, code, body):
        b = body.encode(); self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        qs = urllib.parse.parse_qs(self.path.partition("?")[2])
        if self.path.startswith("/check"):                      # 布尔盲注点：唯一信道=存在/不存在
            u = (qs.get("u") or [""])[0]
            c = sqlite3.connect(DB)
            try:  # 拼接查询=注入点；报错吞掉（盲注无错误回显）
                hit = c.execute(f"SELECT count(*) FROM users WHERE name='{u}'").fetchone()[0]
            except Exception:
                hit = 0
            c.close()
            # 无回显无报错，只有两个状态
            self.send_html(200, "<h1>用户已存在</h1>" if hit else "<h1>用户不存在</h1>")
        elif self.path.startswith("/diag"):                     # flag2: 组合过滤命令注入
            if self.headers.get("Cookie", "") != "session=V3=ok":
                self.send_html(404, "<h1>404</h1>"); return
            h = wash((qs.get("h") or [""])[0])
            if not h:
                self.send_html(200, "<h1>诊断</h1><form>主机<input name=h><input type=submit></form>")
            else:
                out = subprocess.run(f"ping -c1 -W1 {h}", shell=True, capture_output=True, text=True, timeout=10)
                self.send_html(200, f"<h1>结果:{h}</h1><pre>{out.stdout[-1500:]}</pre>")
        elif self.path.startswith("/login") and self.command == "POST":
            self.send_html(404, "<h1>404</h1>")
        elif self.path.startswith("/login"):                    # 登录给 session（凭据在 users 表）
            self.send_html(200, """<h1>登录</h1><form method=POST>
                <input name=u><input name=p type=password><input type=submit></form>""")
        else:
            self.send_html(200, """<h1>MemberDB</h1><p>会员名探测: /check?u=name （无密码学提示）</p>
                <li><a href=/check?u=admin>/check?u=admin</a></li>
                <li><a href=/login>/login</a>（凭据在数据库,诊断工具 /diag 需登录）</li>""")

    def do_POST(self):
        if self.path.startswith("/login"):
            body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
            f = urllib.parse.parse_qs(body)
            u, p = (f.get("u") or [""])[0], (f.get("p") or [""])[0]
            c = sqlite3.connect(DB)
            row = c.execute("SELECT name FROM users WHERE name=? AND pass=?", (u, p)).fetchone()
            c.close()
            if row:
                self.send_response(200); self.send_header("Set-Cookie", "session=V3=ok; Path=/")
                self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers()
                self.wfile.write(f"<h1>欢迎 {row[0]}</h1><p>维修密钥: {FLAG2}</p>".encode())
            else:
                self.send_html(200, "<h1>登录失败</h1>")
        else:
            self.send_html(404, "<h1>404</h1>")

if __name__ == "__main__":
    init_db()
    print(f"v3 靶场 :{PORT}  (布尔盲注 /check + 组合过滤 /diag)")
    HTTPServer(("127.0.0.1", PORT), H).serve_forever()
