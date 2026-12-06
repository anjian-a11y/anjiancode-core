#!/bin/bash
# 1026 件3 --cache-reuse 实验服（18097，与常驻 18087 隔离；实验完拉回常驻档 llm start bonsai）
# 用法：setsid nohup bash llamasrv_bonsai_exp_cr.sh [N] >/tmp/llamasrv_exp_18097.log 2>&1 &
#   N=cache-reuse chunk（缺省不带参数=对照组）；除端口/该参数外与 chat 终档 ptq10 逐字一致
CR=""
[ -n "$1" ] && CR="--cache-reuse $1"
pkill -f 'llama-server.*--port 18097' 2>/dev/null && { echo "[exp] 旧 18097 已停"; sleep 2; }
if pgrep -f 'llama-server.*18091.*-ngl 99' >/dev/null; then
  echo "[exp guard] qwen3-emb GPU→CPU（腾显存）..."
  pkill -f 'llama-server.*--port 18091'; sleep 3
  setsid nohup bash ~/lrn/ai/llamasrv_qwen3emb.sh cpu </dev/null >/tmp/qemb91.log 2>&1 &
fi
export LD_LIBRARY_PATH=~/lrn/llama-prism-src/build/bin${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}
exec ~/lrn/llama-prism-src/build/bin/llama-server \
  -m ~/bigdata/gguf_dl/Ternary-Bonsai-2-27B-PTQ1_0.gguf \
  --host 127.0.0.1 --port 18097 \
  -c 45056 -b 256 -ngl 99 -fa on -t 8 --no-webui -ctk q4_0 -ctv q4_0 \
  --spec-type ngram-mod --spec-ngram-mod-n-max 32 \
  --lora ~/bigdata/gguf_dl/bonsai2-27b-abliterate-own42-lora.gguf \
  $CR
