#!/bin/bash
# Qwen3-Reranker-4B 精排服务（rag_code.py L2.5 依赖，1005 上线）
# 端口 18093；与 bonsai(18087) 显存互斥，用前确认另一边已停
GGML_BACKEND_PATH=/usr/lib/ollama/cuda_v13/libggml-cuda.so \
LD_LIBRARY_PATH=/usr/lib/ollama:/usr/lib/ollama/cuda_v13 \
/usr/lib/ollama/llama-server \
  -m ~/bigdata2/models/Qwen3-Reranker-4B.Q8_0.gguf \
  --port 18093 -c 8192 -np 2 -ngl 99 -fa on --no-webui --reranking \
  > /tmp/rr4b_srv.log 2>&1 &
echo "rr4b serving :18093, log /tmp/rr4b_srv.log"
