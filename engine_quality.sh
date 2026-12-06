#!/bin/bash
# 引擎多列（投机验证）路径的输出质量检查：直接打印模型正文。
set -u
BIN=~/lrn/llama-prism-src/build/bin
M=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
PORT=18099
pkill -f "llama-server.*$PORT" 2>/dev/null; sleep 1
LLAMA_MTP_CHAIN=1 "$BIN/llama-server" -m "$M" --host 127.0.0.1 --port $PORT \
  -c 8192 -b 256 -ngl 99 -fa on -t 8 --no-webui --parallel 1 \
  --spec-type draft-mtp --spec-draft-n-max 3 > ~/lrn/ai/eng_quality.log 2>&1 &
SRV=$!
for i in $(seq 1 120); do
  curl -sf -o /dev/null "http://127.0.0.1:$PORT/health" && break
  sleep 1
done
curl -s -X POST "http://127.0.0.1:$PORT/v1/completions" -H 'Content-Type: application/json' \
  -d '{"prompt":"Explain why the sky is blue in three sentences.","max_tokens":180,"temperature":0}' \
  | ~/.workbuddy/binaries/python/versions/3.13.12/bin/python3 -c 'import sys,json; d=json.load(sys.stdin); print(d["choices"][0]["text"])'
kill -9 $SRV 2>/dev/null; wait $SRV 2>/dev/null
