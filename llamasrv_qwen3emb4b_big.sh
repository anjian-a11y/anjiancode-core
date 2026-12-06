#!/bin/bash
# qwen3-emb-4B 批量重嵌大档（1007 夜：161 万 chunk L2 全量 + L1 重嵌专用，8G 独占）
# 需先停：bonsai / qemb(18091) / rr4b(18093)——llm stop bonsai 会自动拉这俩，起本档前 pkill 端口
# KV q8_0：16384 ctx 下 KV 1.2G（fp16 2.4G 会顶爆 8G）；4B 原生 2560d，MRL 客户端截 1536d
exec env GGML_BACKEND_PATH=/usr/lib/ollama/cuda_v13/libggml-cuda.so \
  LD_LIBRARY_PATH=/usr/lib/ollama:/usr/lib/ollama/cuda_v13 \
  /usr/lib/ollama/llama-server \
  -m ~/bigdata2/models/Qwen3-Embedding-4B-Q8_0.gguf \
  --host 127.0.0.1 --port 18091 --embeddings --pooling last \
  -c 16384 -b 8192 -ub 2048 -ngl 99 -fa on -ctk q8_0 -ctv q8_0 --no-webui
