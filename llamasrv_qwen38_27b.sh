#!/bin/bash
# Qwen3.8-27B UD-Q4_K_M 定档（1126 接替 bonsai 27B：PTQ1_0 1.75bpw 量化损伤 → 标准 Q4_K_M 现代权重满血）
# 引擎同 PrismML fork（标准 Q4_K_M 原生支持，无需重编）；RX7900XTX 24G：模型 16.5G + bge1.3 + qemb2.2 共存无压力
# 端口 18087 承接 bonsai（agent/coder/proxy 下游 BASE 零改）；--alias qwen38 供 /v1/models 短名
# draft 挂账（首版不挂，先跑正确性基线再 A/B）：
#   标准 MTP:  ~/bigdata2/dl/qwen38-27b/mtp-Qwen3.8-27B-Q4_0.gguf
#   DSpine b16: ~/bigdata2/dl/dspine-b16/Qwen3.8-27B-DSpine-b16-Q4_K_M.gguf（Qwen3.8-27B 特化 MTP，近期发布）
#   挂法: -md <draft.gguf> --spec-draft-type-k q4_0 --spec-draft-type-v q4_0（KV 档可再调）
#   备选 ngram（免 rs cache）: --spec-type ngram-mod --spec-ngram-mod-n-max 32（重复文本 3x+）
# ctx 32768 首版保守（24G 账: 16.5 模型 + KV + compute + bge/qemb ≈ 21G），跑通后按显存余量上调
# 快答开关（Qwen 系模板通用）: 请求体 "chat_template_kwargs":{"enable_thinking":false}
export LD_LIBRARY_PATH=~/lrn/llama-prism-src/build/bin${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}
exec ~/lrn/llama-prism-src/build/bin/llama-server \
  -m ~/bigdata2/dl/qwen38-27b/Qwen3.8-27B-UD-Q4_K_M.gguf \
  --host 127.0.0.1 --port 18087 --alias qwen38 \
  -c 32768 -b 2048 -ngl 99 -fa on -t 8 --no-webui
