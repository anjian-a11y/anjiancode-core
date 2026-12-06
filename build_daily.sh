#!/usr/bin/env bash
# 向量库重建（cron 4:30/19:00 两场调本脚本）
# 0923 修：夜班/白天引擎 BigBang(-ngl 99) 收兵后常驻占 7.4G/8G 卡，bge 上不了 GPU ->
#        cudaMalloc OOM -> build 崩（0923 4:30 场实录，npz 停在 0920 版）
# 流程：战场在跑 -> 跳过 | 杀引擎让位 -> 拉 bge -> build -> 退 bge 还卡
#       （5:30 daystart 战场需引擎独占卡；战场期 rag 检索走 CPU 兜底，实证可跑）
LOG=~/lrn/ai/run/build_daily.log
echo "[build $(date '+%F %T')] 场开始" >> "$LOG"
if pgrep -f '[a]ttack\.py' >/dev/null 2>&1 || pgrep -f '[m]ine\.py' >/dev/null 2>&1; then
  echo "[skip] 战场/挖掘在跑，本场重建跳过" >> "$LOG"; exit 0
fi
# 1004 加：bonsai 常驻在线（占 7.6G 卡）时 bge 上不了 GPU 只能 CPU 22h 必挂，
#        且 pkill 会惊杀在线服务——让位 skip；需重建时退卡后手动跑本脚本
if curl -s -m 2 http://127.0.0.1:18087/v1/models >/dev/null 2>&1; then
  echo "[skip] bonsai(18087) 在线占卡，本场跳过；需要重建请先停 18087 再手动跑" >> "$LOG"; exit 0
fi
pkill -f 'llama-server' 2>/dev/null; sleep 5
if ! curl -s -m 2 http://127.0.0.1:18088/v1/models >/dev/null 2>&1; then
  # 1004 修：全量 112k 片 CPU 需 22h 必失败（0928 场实录 retry 拒连崩）——GPU 优先
  # （卡空闲时 -ngl 99 实测 ~21 片/s 半小时级）；引擎占卡 cudaMalloc 失败起不来再回落 CPU 看门狗
  B=~/bigdata/ollama/models/blobs/sha256-daec91ffb5dd0c27411bd71f29932917c49cf529a641d0168496c3a501e3062c
  nohup env GGML_BACKEND_PATH=/usr/lib/ollama/cuda_v13/libggml-cuda.so \
    LD_LIBRARY_PATH=/usr/lib/ollama:/usr/lib/ollama/cuda_v13 \
    /usr/lib/ollama/llama-server -m "$B" --host 127.0.0.1 --port 18088 \
    --embeddings --pooling last -ngl 99 -c 32768 -b 4096 -ub 4096 -fa on --no-webui \
    > /tmp/bge_gpu.log 2>&1 &
  sleep 15
  curl -s -m 2 http://127.0.0.1:18088/v1/models >/dev/null 2>&1 \
    || nohup ~/lrn/ai/llamasrv_bge.sh > /tmp/bge_cpu.log 2>&1 &
fi
cd ~/lrn/ai_rag_tool || exit 1
~/lrn/ai/venv/bin/python rag_vec.py build >> "$LOG" 2>&1
rc=$?
pkill -f 'port 18088' 2>/dev/null
echo "[build $(date '+%F %T')] 场结束 rc=$rc，bge 已退卡" >> "$LOG"
