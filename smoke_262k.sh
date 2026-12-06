#!/bin/bash
# 冒烟：用用户的真实引擎配置（262144 ctx + q4_0 KV）跑一次，确认不 OOM 且速度正常。
set -u
BIN=~/lrn/llama-prism-src/build/bin
M=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
PORT=18099
pkill -f "llama-server.*$PORT" 2>/dev/null; sleep 1
LLAMA_MTP_CHAIN=1 "$BIN/llama-server" -m "$M" --host 127.0.0.1 --port $PORT \
  -c 262144 -b 256 -ngl 99 -fa on -t 8 --no-webui --parallel 1 \
  --cache-type-k q4_0 --cache-type-v q4_0 \
  --spec-type draft-mtp --spec-draft-n-max 3 \
  > ~/lrn/ai/eng_262k.log 2>&1 &
SRV=$!

for i in $(seq 1 180); do
  curl -sf -o /dev/null "http://127.0.0.1:$PORT/health" && break
  kill -0 $SRV 2>/dev/null || { echo "启动失败"; grep -iE "error|oom|out of memory" ~/lrn/ai/eng_262k.log | tail -5; exit 1; }
  sleep 1
done

# 显存峰值
VR=$(cat /sys/class/drm/card1/device/mem_info_vram_used)
echo "加载后 VRAM = $((VR/1024/1024)) MiB / 24560 MiB，余量 $(( (24560 - VR/1024/1024) )) MiB"

for k in 1 2; do
  R=$(curl -s -X POST "http://127.0.0.1:$PORT/v1/completions" -H 'Content-Type: application/json' \
      -d '{"prompt":"Write a paragraph about rain.","max_tokens":256,"ignore_eos":true,"temperature":0}' -w '\n%{time_total}')
  TOK=$(echo "$R" | grep -o '"completion_tokens":[0-9]*' | tail -1 | cut -d: -f2)
  T=$(echo "$R" | tail -1)
  awk -v t="$TOK" -v s="$T" -v k="$k" 'BEGIN{printf "  第%d次: %d tok / %.2fs = %.2f tok/s\n", k, t, s, t/s}'
done
grep -iE "kv cache|graph splits|error" ~/lrn/ai/eng_262k.log | tail -3
kill -9 $SRV 2>/dev/null; wait $SRV 2>/dev/null
echo "冒烟完成"
