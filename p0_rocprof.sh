#!/bin/bash
# Phase 0b：rocprofv3 采 kernel 时间线
# 跑固定负载后正常退出，让 profiler 落盘
set -u
OUT="${1:?输出目录}"
BIN=~/lrn/llama-prism-src/build/bin
MODEL=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
export LD_LIBRARY_PATH=$BIN:/opt/rocm-7.2.4/lib
mkdir -p "$OUT"; rm -f "$OUT"/*.csv "$OUT"/*.json 2>/dev/null

pkill -f "llama-server.*18099" 2>/dev/null; sleep 2

PROF=/opt/rocm-7.2.4/bin/rocprofv3
"$PROF" --kernel-trace -f csv -d "$OUT" -o trace -- \
  "$BIN/llama-server" -m "$MODEL" --host 127.0.0.1 --port 18099 \
  -c 16384 -b 256 -ngl 99 -fa on -t 8 --no-webui --parallel 1 \
  > "$OUT/server.log" 2>&1 &
PP=$!

for i in $(seq 1 90); do
  curl -sf http://127.0.0.1:18099/health >/dev/null 2>&1 && { echo "就绪"; break; }
  sleep 2
done
curl -sf http://127.0.0.1:18099/health >/dev/null || { echo "!! 未就绪"; tail -20 "$OUT/server.log"; kill -9 $PP; exit 1; }

# 预热
curl -s http://127.0.0.1:18099/completion -H 'Content-Type: application/json' \
  -d '{"prompt":"hello","n_predict":16,"temperature":0,"ignore_eos":true}' >/dev/null

LONG='请详细解释 Transformer 中自注意力机制的完整计算过程，包括查询、键、值三个投影矩阵各自的作用，缩放点积的每一步，softmax 归一化为什么必需，以及多头注意力相对于单头的实际收益。接着说明位置编码的几种主流做法及其取舍，再讨论因果掩码在训练和推理阶段的差异。'
PJ=$(/usr/bin/python3 -c "import json,sys;print(json.dumps(sys.argv[1]))" "$LONG")

# 采 2 条各 128 token 的纯解码
for k in 1 2; do
  curl -s http://127.0.0.1:18099/completion -H 'Content-Type: application/json' \
    -d "{\"prompt\":$PJ,\"n_predict\":128,\"temperature\":0,\"ignore_eos\":true,\"cache_prompt\":false}" \
    | /usr/bin/python3 -c "import sys,json;d=json.load(sys.stdin);t=d.get('timings',{});print(f\"  第{$k}条: {t.get('predicted_n')} tok @ {t.get('predicted_per_second',0):.1f} tok/s\")"
done

echo "== 停止（让 profiler 落盘）=="
kill -TERM $PP 2>/dev/null
for i in $(seq 1 30); do kill -0 $PP 2>/dev/null || break; sleep 1; done
kill -9 $PP 2>/dev/null
sleep 3
pkill -f rocprofv3 2>/dev/null; sleep 1
ls -lh "$OUT"/*.csv 2>/dev/null | awk '{print $5, $9}'
