# 2026-10-14 21:10:15

**① 任务模式一句话**
网页数据抓取：用 Python `requests` + `BeautifulSoup` 解析目标页面，通过本机代理（`http://127.0.0.1:17891`）请求，带重试机制，将结构化数据保存为 JSON。

**② 方法要点**
- 开局先读 `~/lrn/ai/env_facts.md` 确认代理端口与网络策略，再 `ls` 确认目标目录为空。
- 脚本核心：`requests.get(url, proxies={"http": "http://127.0.0.1:17891"})`，配合 `for i in range(5)` 循环处理 502/超时等异常。
- 解析使用 `BeautifulSoup(html, 'html.parser')`，定位 `span.text` 和 `small.author` 等标签，构建列表后 `json.dump` 落盘。
- 验证：运行脚本后，用 `python3 -c` 加载 JSON 并断言长度及字段完整性。

**③ 关键命令**

```bash
# 1. 查环境事实 & 确认目录
cat ~/lrn/ai/env_facts.md | head -20; ls -la /tmp/crawler_test/

# 2. 写入爬虫脚本 (示例结构)
cat > /tmp/crawler_test/crawler.py <<'EOF'
import json, time, requests
from bs4 import BeautifulSoup

PROXY = {"http": "http://127.0.0.1:17891", "https": "http://127.0.0.1:17891"}
URL = "http://quotes.toscrape.com/"

def fetch(url):
    for i in range(5):
