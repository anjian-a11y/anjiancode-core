#!/bin/bash
# GDN 融合的逐位一致性验证：同一 prompt，temp=0，开/关各生成 96 token，逐字对比。
set -u
BIN=~/lrn/llama-prism-src/build/bin
M=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
P="Explain in detail why the sky appears blue, and what makes sunsets red."
OUT=${1:-~/lrn/ai/gdn_ab}

run() { # $1=标签 $2=env前缀
  env $2 $BIN/llama-cli -m "$M" -p "$P" -n 96 -ngl 99 -fa 1 -t 8 --no-warmup -st --temp 0 \
      2>/dev/null | sed -n '/Start thinking/,/Prompt:/p' > "$OUT.$1.txt"
  echo "$1: $(wc -c < "$OUT.$1.txt") 字节"
}

run on  ""
run off "GGML_CUDA_GDN_FUSION_AMD=0"
if diff -q "$OUT.on.txt" "$OUT.off.txt" >/dev/null; then
  echo "RESULT: 逐位一致"
else
  echo "RESULT: 存在差异"; diff "$OUT.on.txt" "$OUT.off.txt" | head -20
fi
