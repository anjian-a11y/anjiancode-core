#!/bin/bash
# 逐位一致性校验：同一 prompt、temp=0、96 token，比较某个融合开关开/关的生成文本。
# 用法: ab_bitwise.sh <输出前缀> <开关名>
set -u
BIN=~/lrn/llama-prism-src/build/bin
M=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
P="Explain in detail why the sky appears blue, and what makes sunsets red."
OUT="${1:?前缀}"
VAR="${2:?开关名}"

gen() {
  env "$@" "$BIN/llama-cli" -m "$M" -p "$P" -n 96 -ngl 99 -fa 1 -t 8 --no-warmup -st --temp 0 2>/dev/null \
    | sed -n '/Start thinking/,/Prompt:/p' | grep -v 'Prompt:'
}

gen > "$OUT.on.txt"
gen "$VAR=0" > "$OUT.off.txt"

echo "on=$(wc -c < "$OUT.on.txt") 字节  off=$(wc -c < "$OUT.off.txt") 字节"
if diff -q "$OUT.on.txt" "$OUT.off.txt" >/dev/null; then
  echo "RESULT: 逐位相同"
else
  echo "RESULT: 有差异"
  diff "$OUT.on.txt" "$OUT.off.txt" | head -12
fi
