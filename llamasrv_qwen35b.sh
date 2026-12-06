#!/bin/bash
# qwen3.6:35b (A3B MoE, 总参35B/激活3B, Q4) 裸 llama-server——照 llamasrv_bigbang_q4km.sh 模式
# 权重直接用 Ollama blob（21.7GB），绕开 Ollama fork mmap 缺页（BigBang 实测 prefill 600→965 的教训）
# A3B 结构：256选8 类稀疏专家，注意力+共享层全上 GPU，专家层按 -ncmoe 分 CPU/GPU
# 8G 卡：权重 21.7G 只能 ~1/3 进显存，-ncmoe 30 实测定档（2026-09-19：ncmoe30=7.67G/42.4tok/s，ncmoe32=6.7G/40.3tok/s，再压显存爆）
# 端口 18086, OpenAI 兼容 /v1/chat/completions
CUDA_VISIBLE_DEVICES=0 \
GGML_BACKEND_PATH=/usr/lib/ollama/cuda_v13/libggml-cuda.so \
LD_LIBRARY_PATH=/usr/lib/ollama:/usr/lib/ollama/cuda_v13 \
exec /usr/lib/ollama/llama-server \
  -m ~/bigdata/ollama/models/blobs/sha256-d372de8e934898a59e6ccfabc3368474711384d8f1fd4d22d87a3f0a45400cdc \
  --host 127.0.0.1 --port 18086 \
  -c ${QWEN_CTX:-20480} -ngl 99 -ncmoe ${QWEN_NCMOE:-30} -np 1 \
  -fa on --cache-type-k q8_0 --cache-type-v q8_0 \
  -b 512 -ub 512 -lm none --no-webui
