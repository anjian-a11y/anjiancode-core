#!/bin/bash
# Phase 0：bonsai 裸跑 baseline + 带宽占用率实采
# 用法: phase0.sh <输出目录> [额外 llama-server 参数...]
set -u
OUT="${1:?输出目录}"; shift
BIN=~/lrn/llama-prism-src/build/bin
MODEL=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
PORT=18099
PY=/usr/bin/python3

mkdir -p "$OUT"; chmod 777 "$OUT"
export LD_LIBRARY_PATH="$BIN"

pkill -f "llama-server.*--port $PORT" 2>/dev/null; sleep 2

echo "== 启动 llama-server =="
"$BIN/llama-server" -m "$MODEL" --host 127.0.0.1 --port $PORT \
  -c 16384 -b 256 -ngl 99 -fa on -t 8 --no-webui --parallel 1 "$@" \
  > "$OUT/server.log" 2>&1 &
SPID=$!

for i in $(seq 1 90); do
  if curl -sf "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then echo "就绪（${i}0% 内）"; break; fi
  sleep 2
  kill -0 $SPID 2>/dev/null || { echo "!! 引擎提前退出"; tail -20 "$OUT/server.log"; exit 1; }
done
curl -sf "http://127.0.0.1:$PORT/health" >/dev/null || { echo "!! 未就绪"; tail -20 "$OUT/server.log"; exit 1; }

# 显存占用
echo "显存: $(awk '{printf "%.2f GB", $1/1073741824}' /sys/class/drm/card1/device/mem_info_vram_used)"

# 预热一次（不计入）
curl -s "http://127.0.0.1:$PORT/v1/completions" -H 'Content-Type: application/json' \
  -d '{"prompt":"def fib(n):","n_predict":32,"temperature":0,"stream":false}' >/dev/null

echo "== 采样 + 压测 =="
$PY ~/lrn/ai/bonsai_mon.py 50 0.1 "$OUT/mon.json" > "$OUT/mon.txt" 2>&1 &
MON=$!

$PY - "$PORT" <<'PY'
import json, sys, time, urllib.request
port = sys.argv[1]
prompt = """请优化下面这段 Python 代码，说明瓶颈并给出改写版本：

```python
class LRUCache:
    def __init__(self, capacity):
        self.cap = capacity
        self.d = {}
        self.order = []

    def get(self, key):
        if key in self.d:
            self.order.remove(key)
            self.order.append(key)
            return self.d[key]
        return -1

    def put(self, key, value):
        if key in self.d:
            self.order.remove(key)
        elif len(self.d) >= self.cap:
            oldest = self.order.pop(0)
            del self.d[oldest]
        self.d[key] = value
        self.order.append(key)

    def stats(self):
        total = 0
        for k in self.d:
            total += len(str(self.d[k]))
        return total
```

要求：保持接口不变，把 get / put 做到 O(1)，并让 stats 不再每次遍历全部键。
"""
body = json.dumps({"prompt": prompt, "n_predict": 200, "temperature": 0,
                   "stream": False, "cache_prompt": False}).encode()
t_end = time.time() + 40
n = 0
while time.time() < t_end:
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/completions", body,
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            json.loads(r.read())
        n += 1
    except Exception as e:
        print("请求失败", e); break
print(f"完成 {n} 次请求")
PY

wait $MON 2>/dev/null
cat "$OUT/mon.txt"

echo "== 计时（取 server.log 的 print_timing）=="
grep -oE "prompt eval time =.*|eval time =.*" "$OUT/server.log" | tail -8

echo "== 收尾 =="
kill $SPID 2>/dev/null; sleep 3; kill -9 $SPID 2>/dev/null
echo "显存: $(awk '{printf "%.2f GB", $1/1073741824}' /sys/class/drm/card1/device/mem_info_vram_used)"
