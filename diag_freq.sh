#!/bin/bash
# 负载下采样 GPU 频率/功耗/占用
set -u
BIN=~/lrn/llama-prism-src/build/bin
M=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
export LD_LIBRARY_PATH=$BIN:/opt/rocm-7.2.4/lib
D=/sys/class/drm/card1/device
H=$(ls -d $D/hwmon/hwmon* | head -1)

$BIN/llama-bench -m $M -p 0 -n 256 -r 1 -ngl 99 -fa 1 -t 8 > ~/lrn/ai/bench_tmp.txt 2>&1 &
BP=$!
sleep 2.5

echo "时间   SCLK   MCLK   功耗  温度  GPU%  MEM%"
for i in $(seq 1 12); do
  s=$(cat $H/freq1_input 2>/dev/null); s=$(( ${s:-0} / 1000000 ))
  p=$(cat $H/power1_average 2>/dev/null); p=$(( ${p:-0} / 1000000 ))
  t=$(cat $H/temp1_input 2>/dev/null); t=$(( ${t:-0} / 1000 ))
  g=$(cat $D/gpu_busy_percent 2>/dev/null); g=${g:-0}
  m=$(cat $D/mem_busy_percent 2>/dev/null); m=${m:-0}
  # 显存当前档位
  mc=$(cat $D/pp_dpm_mclk 2>/dev/null | grep '\*' | awk '{print $2}')
  printf "%2d   %4d  %6s  %4dW  %3dC  %3d%%  %3d%%\n" "$i" "$s" "${mc:-?}" "$p" "$t" "$g" "$m"
  sleep 0.6
done

wait $BP 2>/dev/null
grep tg128 ~/lrn/ai/bench_tmp.txt | sed 's/^ *//'
