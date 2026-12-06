#!/bin/bash
# Qwen2.5-VL-7B 评帧闸专用（1024 搭建）：vl_judge.py 的评分后端，端口 18092
# 模型: Q4_K_M 4.68G + mmproj Q8_0 853MB，标准 GGUF 走 /usr/lib/ollama/llama-server（cuda_v13，--mmproj 已验支持）
# 互斥: 与 bonsai(18087, 7467M) 在 8G 卡硬互斥——本脚本自治踢 bonsai + bge/qemb 降 CPU
# 用法: 先确认无 agent/bonsai 任务在跑（踢了=断粮），评完 `llm start bonsai` 拉回（先等嵌入任务收尾，防挂死）
# shortcut: 仅 GPU 单档（CPU 档 vl 慢到无用不设），何时升级: ≥12G 卡可与 bonsai 共存免换挡
pkill -f 'llama-server.*--port 18087' && { echo "[guard] bonsai 18087 已停（腾 ~7.4G）"; sleep 5; }
if pgrep -f 'llama-server.*18088.*-ngl 99' >/dev/null; then
  echo "[guard] bge-m3 GPU→CPU（腾 ~1.1G）..."
  pkill -f 'llama-server.*--port 18088'; sleep 3
  setsid nohup /usr/lib/ollama/llama-server \
    -m ~/bigdata/ollama/models/blobs/sha256-daec91ffb5dd0c27411bd71f29932917c49cf529a641d0168496c3a501e3062c \
    --host 127.0.0.1 --port 18088 --embeddings --pooling last -ngl 0 -c 8192 \
    -b 4096 -ub 4096 -fa on --no-webui </dev/null >/tmp/bgem3.log 2>&1 &
  sleep 2
fi
if pgrep -f 'llama-server.*18091.*-ngl 99' >/dev/null; then
  echo "[guard] qwen3-emb GPU→CPU（rag_code 检索保满血）..."
  pkill -f 'llama-server.*--port 18091'; sleep 3
  setsid nohup bash ~/lrn/ai/llamasrv_qwen3emb.sh cpu </dev/null >/tmp/qemb91.log 2>&1 &
  sleep 2
fi
export GGML_BACKEND_PATH=/usr/lib/ollama/cuda_v13/libggml-cuda.so
export LD_LIBRARY_PATH=/usr/lib/ollama:/usr/lib/ollama/cuda_v13
exec /usr/lib/ollama/llama-server \
  -m ~/bigdata/models/qwen25vl/Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf \
  --mmproj ~/bigdata/models/qwen25vl/mmproj-Qwen2.5-VL-7B-Instruct-Q8_0.gguf \
  --host 127.0.0.1 --port 18092 \
  -c 8192 -ngl 99 -t 8 --no-webui
