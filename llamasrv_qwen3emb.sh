#!/bin/bash
# qwen3-emb-0.6B embed 裸 llama-server（AMD 7900XTX 版，1122 换卡迁移）
# 引擎：上游 llama.cpp b12628 ubuntu-vulkan 预编（RADV），Q8 gguf 标准格式上游直认
# 旧 NVIDIA 起法（stub+cuda_v13 外挂）全废：nvidia-smi 已死、libggml-cuda.so 无设备
M=~/bigdata2/models/Qwen3-Embedding-0.6B-Q8_0.gguf
E=~/lrn/llama-vulkan/llama-b12628/llama-server
MODE=${1:-gpu}
if [ "$MODE" = batch ]; then
  exec "$E" -m "$M" --host 127.0.0.1 --port 18091 --embeddings --pooling last \
    -c 16384 -b 16384 -ub 4096 -ngl 99 -fa on --no-webui
elif [ "$MODE" = gpu ]; then
  exec "$E" -m "$M" --host 127.0.0.1 --port 18091 --embeddings --pooling last \
    -c 8192 -b 2048 -ub 1024 -ngl 99 -fa on --no-webui
else
  # cpu 档 = flash(Gyro-M) 伴跑档。1128d 用完即走：CPU 版常驻 2.5G 在 30G 内存机上挤
  # 专家驻留（1128 实测 resident 19.6→18.5）+ CPU 档推理抢核（waitCPU 瓶颈是核数），
  # 故后台起 + idle 看门狗：60s 采样 /proc CPU 时间，连续 20 分钟增量 <3s（嵌入计算
  # 几乎为零）判空闲自杀，内存/CPU 还给 flash。冷启 ~30s 由调用方承担（llm agent
  # 起跑 ensure_qemb 自愈 / llm qemb cpu 手拉；fieldd 侧 agent 钩子全容错静默降级）。
  # gpu/batch 档不挂（显存档不挤 RAM；batch 是入库长任务不能杀）。
  # -c 2048：嵌入 query 是短文本（skill 检索/fieldd judge），KV 8192→2048 省 ~350MB
  # RSS；batch/ub 不缩保吞吐（compute buffer 非 KV 级大头）。上限注释：rag 入库长文本走 batch 档
  # 1205 CPU 档屏蔽 vulkan ICD：vulkan build -ngl 0 仍 init RADV 吃 ~72MiB VRAM 底账
  # （nvtop/fdinfo 实证）；loader 找不到 ICD→0 设备→不开 amdgpu fd→0 VRAM
  VK_ICD_FILENAMES=/dev/null "$E" -m "$M" --host 127.0.0.1 --port 18091 --embeddings --pooling last \
    -c 2048 -b 2048 -ub 1024 -ngl 0 -t 4 -fa on --no-webui &
  pid=$!
  idle=0; prev=0
  while kill -0 "$pid" 2>/dev/null; do
    sleep 60
    cur=$(awk -F')' '{split($2,a," "); print a[12]+a[13]}' /proc/$pid/stat 2>/dev/null) || break
    d=$((cur - prev)); prev=$cur
    if [ "$d" -lt 300 ]; then idle=$((idle+1)); else idle=0; fi
    if [ "$idle" -ge 20 ]; then
      kill "$pid" 2>/dev/null
      echo "[qemb-watchdog] 空闲 20 分钟自杀（要用：llm qemb cpu，或 llm agent 起跑自动拉）"
      break
    fi
  done
  wait "$pid" 2>/dev/null
fi
