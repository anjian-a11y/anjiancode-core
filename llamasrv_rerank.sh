#!/bin/bash
# bge-reranker-v2-m3 精排服务（llama-server 原生 --rerank，GPU，与 18088 bge-m3 共存）
# 端口 18089，/v1/rerank；被 rag_code.py retrieve 层调用
exec env GGML_BACKEND_PATH=/usr/lib/ollama/cuda_v13/libggml-cuda.so \
  LD_LIBRARY_PATH=/usr/lib/ollama:/usr/lib/ollama/cuda_v13 \
  /usr/lib/ollama/llama-server \
  -m ~/bigdata/gguf_dl/bge-reranker-v2-m3-q4_k_m.gguf \
  --host 127.0.0.1 --port 18089 \
  --embeddings --pooling rank --rerank \
  -ngl 99 -c 4096 -b 8192 -ub 4096 --no-webui
