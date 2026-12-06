#!/bin/bash
# 引擎级吞吐（含 MTP 投机验证）：短 ctx、固定口径、逐请求计时。
# 为什么短 ctx：吞吐在短 ctx 下与 262k 基本相同，但显存安全（不会挤爆桌面）。
set -u
BIN=~/lrn/llama-prism-src/build/bin
M=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
PORT=18099
TAG="${1:-x}"
CTX="${2:-8192}"
NTOK="${3:-256}"
NMAX="${4:-3}"

pkill -f "llama-server.*$PORT" 2>/dev/null
sleep 1

LLAMA_MTP_CHAIN=1 "$BIN/llama-server" -m "$M" --host 127.0.0.1 --port $PORT \
  -c "$CTX" -b 256 -ngl 99 -fa on -t 8 --no-webui --parallel 1 \
  --spec-type draft-mtp --spec-draft-n-max "$NMAX" \
  > ~/lrn/ai/eng_$TAG.log 2>&1 &
SRV=$!

for i in $(seq 1 120); do
  # -f：503（模型还在加载）时返回非零，否则 curl 对任何 HTTP 响应都算成功
  curl -sf -o /dev/null "http://127.0.0.1:$PORT/health" && break
  kill -0 $SRV 2>/dev/null || { echo "服务启动失败，见 eng_$TAG.log"; tail -5 ~/lrn/ai/eng_$TAG.log; exit 1; }
  sleep 1
done

req() {
  curl -s -X POST "http://127.0.0.1:$PORT/v1/completions" \
    -H 'Content-Type: application/json' \
    -d "{\"prompt\":\"Write a short paragraph about the ocean.\",\"max_tokens\":$NTOK,\"ignore_eos\":true,\"temperature\":0}" \
    -w '\n%{time_total}'
}

# 预热一次（含 KV/graph 建立），不计入
req > /dev/null

for k in 1 2 3; do
  R=$(req)
  TOK=$(echo "$R" | grep -o '"completion_tokens":[0-9]*' | tail -1 | cut -d: -f2)
  T=$(echo "$R" | tail -1)
  awk -v t="$TOK" -v s="$T" -v k="$k" 'BEGIN{printf "  第%d次: %d tok / %.2fs = %.2f tok/s\n", k, t, s, t/s}'
done

kill -9 $SRV 2>/dev/null
wait $SRV 2>/dev/null
echo "[$TAG] 完成"
