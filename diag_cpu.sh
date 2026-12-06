#!/bin/bash
# 诊断：decode 期间 CPU 是否成为瓶颈
set -u
BIN=~/lrn/llama-prism-src/build/bin
MODEL=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
export LD_LIBRARY_PATH=$BIN:/opt/rocm-7.2.4/lib

CPU_FIRST=$(awk '/^cpu /{print $2+$3+$4+$7+$8, $5+$6}' /proc/stat)
T0=$(date +%s.%N)

$BIN/llama-bench -m "$MODEL" -p 0 -n 128 -r 1 -ngl 99 -fa 1 -t "${1:-8}" 2>/dev/null | grep tg128 &
BPID=$!
wait $BPID

T1=$(date +%s.%N)
CPU_LAST=$(awk '/^cpu /{print $2+$3+$4+$7+$8, $5+$6}' /proc/stat)

python3 - "$CPU_FIRST" "$CPU_LAST" "$T0" "$T1" <<'PY'
import sys
f = sys.argv[1].split(); l = sys.argv[2].split()
tot = int(l[0]) - int(f[0]); idle = int(l[1]) - int(f[1])
busy = tot - idle
n = __import__("os").cpu_count()
print(f"CPU 整体占用: {100*busy/tot:.0f}%  ({busy/n/100:.2f} 核等效 / {n} 线程)")
PY
