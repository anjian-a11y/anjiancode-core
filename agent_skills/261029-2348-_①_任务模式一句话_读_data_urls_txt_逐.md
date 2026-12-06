# 2026-10-29 23:48:20

**① 任务模式一句话**：读 `data/urls.txt` 逐行 URL，用 Python `urllib` 发 GET 请求（2s 超时），收到任意 HTTP 响应判 OK、超时/连接失败判 FAIL，结果写 `out/status.txt`。

**② 方法要点**：
- 用 `urllib.request.urlopen(url, timeout=2)` 发请求，捕获 `urllib.error.URLError`/`socket.timeout` 判 FAIL
- 路径用 `os.path.dirname(os.path.dirname(os.path.abspath(__file__)))` 定位项目根，避免 CWD 漂移
- 输出格式严格 `URL OK` / `URL FAIL`，每行一条，与验收 grep 模式匹配

**③ 关键命令**：
```bash
cat > out/check.py << 'EOF'
#!/usr/bin/env python3
import os, urllib.request, urllib.error
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URLS = os.path.join(BASE, "data", "urls.txt")
OUT = os.path.join(BASE, "out", "status.txt")
lines = []
with open(URLS) as f:
    for line in f:
        url = line.strip()
        if not url: continue
        try:
            urllib.request.urlopen(url, timeout=2)
            lines.append(f"{url} OK")
        except Exception:
            lines.append(f"{url} FAIL")
with open(OUT, "w") as f:
    f.write("\n".join(lines) + "\n")
EOF
python3 out/check.py
```
