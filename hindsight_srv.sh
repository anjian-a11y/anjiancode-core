#!/bin/bash
# hindsight 记忆服务：LLM=bonsai(18087) embedding=bge-m3(18088) reranker=CPU MiniLM
# 端口 8888，pg0 内嵌 postgres(5432)，MCP: /mcp；stop: pkill -f "hindsight-api --port 8888"
export CUDA_VISIBLE_DEVICES=          # 显存让给 bonsai；MiniLM reranker CPU 跑够用
export HF_HUB_OFFLINE=1               # reranker 模型已进 ~/.cache/huggingface，禁外联
export HF_ENDPOINT=https://hf-mirror.com
export https_proxy=http://127.0.0.1:17891 http_proxy=http://127.0.0.1:17891
# 1011 夜班实证：LLM/embedding 全本地端点被 httpx 走 17891 代理转发→TimeoutError 连环（retain 全 300s 挂死）
export no_proxy=127.0.0.1,localhost NO_PROXY=127.0.0.1,localhost
export HINDSIGHT_API_LLM_PROVIDER=openai
export HINDSIGHT_API_LLM_BASE_URL=http://127.0.0.1:18087/v1
export HINDSIGHT_API_LLM_API_KEY=dummy
export HINDSIGHT_API_LLM_MODEL=~/bigdata/gguf_dl/Ternary-Bonsai-2-27B-PTQ1_0.gguf
# 1011 夜班：think 自由化下抽事实 33~400s+ 不稳，120s 内部 timeout 连环挂——抽事实走快答开关 + timeout 600 兜底
export HINDSIGHT_API_LLM_TIMEOUT=600 HINDSIGHT_API_RETAIN_LLM_TIMEOUT=600
export HINDSIGHT_API_LLM_EXTRA_BODY='{"chat_template_kwargs":{"enable_thinking":false}}'
export HINDSIGHT_API_EMBEDDINGS_PROVIDER=openai
export HINDSIGHT_API_EMBEDDINGS_OPENAI_BASE_URL=http://127.0.0.1:18088/v1
export HINDSIGHT_API_EMBEDDINGS_OPENAI_API_KEY=dummy
export HINDSIGHT_API_EMBEDDINGS_OPENAI_MODEL=sha256-daec91ffb5dd0c27411bd71f29932917c49cf529a641d0168496c3a501e3062c
mkdir -p ~/lrn/ai/run
exec ~/lrn/hindsight_venv/bin/hindsight-api --port 8888 --log-level info >> /tmp/hindsight_srv.log 2>&1
