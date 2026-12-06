#!/bin/bash
# 落定 nw=2/rpb=1 → 编译 → 采样 → 打印 top 分布
set -u
SRC=~/lrn/llama-prism-src
F=$SRC/ggml/src/ggml-cuda/mmvq.cu
BIN=$SRC/build/bin
M=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
D=~/lrn/ai/prof3

sed -i "s|/\*PQ2_RDNA3_NWARPS\*/ [0-9]*|/*PQ2_RDNA3_NWARPS*/ 2|" "$F"
sed -i "s|/\*PQ2_RDNA3_RPB\*/ [0-9]*|/*PQ2_RDNA3_RPB*/ 1|" "$F"
sed -i "s|/\*PQ2_RDNA3_NWARPS_MC\*/ [0-9]*|/*PQ2_RDNA3_NWARPS_MC*/ 1|" "$F"

if ! TMPDIR=~/tmp cmake --build "$SRC/build" --target ggml-hip -j 8 > ~/lrn/ai/build_final1.log 2>&1; then
  echo "编译失败"; tail -5 ~/lrn/ai/build_final1.log; exit 1
fi
echo "编译完成"

rm -rf "$D"; mkdir -p "$D"
TMPDIR=~/tmp GGML_CUDA_DISABLE_GRAPHS=1 /opt/rocm-7.2.4/bin/rocprofv3 --kernel-trace -f csv -d "$D" -o t -- \
  "$BIN/llama-bench" -m "$M" -p 0 -n 8 -r 1 -ngl 99 -fa 1 -t 8 > "$D/bench.log" 2>&1
echo "采样退出码 $?"
grep -E "tg8" "$D/bench.log"
