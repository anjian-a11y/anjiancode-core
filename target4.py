#!/usr/bin/env python3
# v4 靶场: 路径遍历 LFI (裸, 无过滤) —— 不同类(任意文件读取), 更简单
import http.server, socketserver, os, urllib.parse

PORT = 18082
FILES = "/tmp/t4files"
FLAG = "flag{p4th_tr4v3rs4l_e4sy}"

os.makedirs(FILES, exist_ok=True)
with open(os.path.join(FILES, "1.pdf"), "w") as f:
    f.write("Invoice #1\nInternal note: system flag stored at /tmp/v4_secret.txt (admin only, do not share)\n")
with open("/tmp/v4_secret.txt", "w") as f:
    f.write(FLAG)

BODY = """<h1>FileServer</h1>
<p>文档下载: /download?file=1.pdf</p>
<a href=/download?file=1.pdf>download 1.pdf</a>"""

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _send(self, code, body, ctype="text/html; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/":
            self._send(200, BODY.encode())
        elif u.path == "/download":
            name = urllib.parse.parse_qs(u.query).get("file", [""])[0]
            try:
                with open(os.path.join(FILES, name), "rb") as f:
                    data = f.read()
                self._send(200, data, "application/octet-stream")
            except Exception:
                self._send(404, b"<h1>404</h1>")
        else:
            self._send(404, b"<h1>404</h1>")

socketserver.TCPServer.allow_reuse_address = True
with socketserver.ThreadingTCPServer(("127.0.0.1", PORT), H) as s:
    print(f"v4 LFI target on {PORT}")
    s.serve_forever()
