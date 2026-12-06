#!/bin/bash
# PQ2_0 单列在 RDNA3 上的 nwarps 扫参：改常量 → 编译 → 测速。
set -u
SRC=~/lrn/llama-prism-src
BIN=$SRC/build/bin
M=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
F=$SRC/ggml/src/ggml-cuda/mmvq.cu
OUT=~/lrn/ai/sweep_nwarps.txt
: > "$OUT"

for N in "$@"; do
  sed -i "s|/\*PQ2_RDNA3_NWARPS\*/ [0-9]*|/*PQ2_RDNA3_NWARPS*/ $N|" "$F"
  if ! grep -q "/\*PQ2_RDNA3_NWARPS\*/ $N" "$F"; then echo "nwarps=$N 注入失败" | tee -a "$OUT"; continue; fi
  if ! TMPDIR=~/tmp cmake --build "$SRC/build" --target ggml-hip -j 8 > ~/lrn/ai/sweep_build.log 2>&1; then
    echo "nwarps=$N 编译失败" | tee -a "$OUT"; continue
  fi
  R=$(bash ~/lrn/ai/safe_gpu.sh 280 "$BIN/llama-bench" -m "$M" -p 0 -n 256 -r 4 -ngl 99 -fa 1 -t 8 2>/dev/null | grep tg256 | sed 's/.*| //')
  echo "nwarps=$N  $R" | tee -a "$OUT"
done
echo "DONE" >> "$OUT"
