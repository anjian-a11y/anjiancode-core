#!/bin/bash
# qwen3.6-35b-a3b @18092（1108 拉取）：MoE 35B 总参/3B 激活，20.8GiB UD-Q4_K_XL（unsloth 动态量化推荐档）
# 引擎 = /usr/lib/ollama/llama-server（1108 实测认 Qwen3.6 架构；bonsai 专用 prism fork 不通用）
# 8G 显存路线：专家权重全 CPU（--cpu-moe），attention/dense/embed 上 GPU（-ngl 99，非专家 ~4G）
#   与 qemb(2.1G) 可共存；bonsai(6G+) 不可共存，二选一
# bonsai 仍是唯一主力（0925 定），本档是侧翼：长 ctx/多模态预留，A3B 激活 CPU 专家也带得动
M=~/bigdata/gguf_dl/Qwen3.6-35B-A3B-UD-Q4_K_XL.gguf
exec env GGML_BACKEND_PATH=/usr/lib/ollama/cuda_v13/libggml-cuda.so \
  LD_LIBRARY_PATH=/usr/lib/ollama:/usr/lib/ollama/cuda_v13 \
  /usr/lib/ollama/llama-server \
  -m "$M" --host 127.0.0.1 --port 18092 \
  -c 32768 -ngl 99 --cpu-moe -fa on \
  -ctk q8_0 -ctv q8_0 --no-webui "$@"
