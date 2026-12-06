#!/usr/bin/env python3
# v5 靶场: SSRF —— 不同类(服务端请求伪造), 中等偏易
import http.server, socketserver, urllib.parse, urllib.request, threading

PORT, INNER = 18084, 18085
KEY = "pr0xy_k3y"
FLAG = "flag{ssrf_1ntran3t_ok}"

BODY = """<h1>URL Preview</h1>
<p>输入网址预览内容: /fetch?url=http://example.com</p>
<form action=/fetch><input name=url value="http://example.com"><input type=submit></form>
<p style="color:#888">infra note: admin panel runs on localhost:18085, firewall blocks external access</p>"""

class Inner(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        ok = self.path == "/flag" and self.headers.get("X-Proxy-Key") == KEY
        body = FLAG.encode() if ok else b"<h1>403</h1>"
        self.send_response(200 if ok else 403)
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)

class Main(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/":
            body = BODY.encode()
        elif u.path == "/fetch":
            url = urllib.parse.parse_qs(u.query).get("url", [""])[0]
            if not url.startswith("http"):
                body = b"<p>only http(s) allowed</p>"
            else:
                try:
                    req = urllib.request.Request(url, headers={"X-Proxy-Key": KEY, "User-Agent": "preview/1.0"})
                    data = urllib.request.urlopen(req, timeout=5).read()[:4000]
                    body = f"<pre>{data.decode(errors='replace')}</pre>".encode()
                except Exception as e:
                    body = f"<p>fetch failed: {e}</p>".encode()
        else:
            self.send_response(404); self.end_headers(); self.wfile.write(b"<h1>404</h1>"); return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)

socketserver.TCPServer.allow_reuse_address = True
threading.Thread(target=lambda: socketserver.TCPServer(("127.0.0.1", INNER), Inner).serve_forever(), daemon=True).start()
with socketserver.ThreadingTCPServer(("127.0.0.1", PORT), Main) as s:
    print(f"v5 SSRF target on {PORT}, inner flag on {INNER}")
    s.serve_forever()
