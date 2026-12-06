set -u
BIN=~/lrn/llama-prism-src/build/bin
MODEL=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
export LD_LIBRARY_PATH=$BIN
$BIN/llama-server -m $MODEL --host 127.0.0.1 --port 18099 -c 16384 -b 256 -ngl 99 -fa on -t 8 --no-webui --parallel 1 > ~/lrn/ai/t2.log 2>&1 &
SP=$!
for i in $(seq 1 60); do curl -sf http://127.0.0.1:18099/health >/dev/null && break; sleep 2; done
show() { /usr/bin/python3 -c "
import sys,json
d=json.load(sys.stdin)
c=d.get('content','')
print('  predicted_n',d.get('tokens_predicted'),'| 输出前60字:',repr(c[:60]))
"; }
echo "--- 1: 短英文 ---"
curl -s http://127.0.0.1:18099/completion -H 'Content-Type: application/json' -d '{"prompt":"def fib(n):","n_predict":32,"temperature":0}' | show
echo "--- 2: 中文长 prompt（我原来的）---"
curl -s http://127.0.0.1:18099/completion -H 'Content-Type: application/json' -d '{"prompt":"请阅读下面的 Python 代码并给出优化方案。\n```python\nclass A:\n    def f(self):\n        return 1\n```\n请分析并改写。\n","n_predict":32,"temperature":0}' | show
echo "--- 3: 纯中文 ---"
curl -s http://127.0.0.1:18099/completion -H 'Content-Type: application/json' -d '{"prompt":"请解释什么是 LRU 缓存，并给出 Python 实现。","n_predict":32,"temperature":0}' | show
kill $SP 2>/dev/null; sleep 2; kill -9 $SP 2>/dev/null
