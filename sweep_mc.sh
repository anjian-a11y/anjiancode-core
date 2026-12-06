#!/bin/bash
# 引擎级扫参：多列（MC）nwarps。真实口径 = 含 MTP 投机验证。
set -u
SRC=~/lrn/llama-prism-src
F=$SRC/ggml/src/ggml-cuda/mmvq.cu
OUT=~/lrn/ai/sweep_mc.txt
: > "$OUT"

for N in "$@"; do
  sed -i "s|/\*PQ2_RDNA3_NWARPS_MC\*/ [0-9]*|/*PQ2_RDNA3_NWARPS_MC*/ $N|" "$F"
  if ! TMPDIR=~/tmp cmake --build "$SRC/build" --target ggml-hip -j 8 > ~/lrn/ai/sweep_mc_build.log 2>&1; then
    echo "MC=$N 编译失败" | tee -a "$OUT"; continue
  fi
  R=$(bash ~/lrn/ai/safe_gpu.sh 280 bash ~/lrn/ai/engine_bench.sh "mc$N" 8192 256 2>/dev/null \
      | grep -o '[0-9.]* tok/s' | awk '{s+=$1; n++} END{if(n)printf "%.2f", s/n}')
  echo "MC=$N  引擎均值 ${R} tok/s" | tee -a "$OUT"
done
echo DONE >> "$OUT"
