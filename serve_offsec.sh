#!/usr/bin/env bash
# offsec-35b (qwen3.6-35B-A3B MoE) llama-server 精调启动器 —— 2026-09-13 实测甜点 v2
# 实测（8G 5060，32k ctx，fa+KV q8_0，~500tok 长 prompt，agent 每轮 prefill 数千 tok 才是真实场景）:
#   Ollama 自动分层   : prefill 313-403 | 生成 39.5-40.3（稳）
#   旧甜点 9层 ub512  : prefill 550-690 | 生成 28-40（下限差）
#   本配置 10层 ub256 : prefill 448-500 | 生成 35.8-44.8 ← 生成下限最高，最差组合轮耗时最优
# 边界（均实测）: 11 层专家推理必崩（运行时 buffer 峰值顶穿 8G，核心转储）；10 层须配 ub256+b1024
#   压 buffer（7331MiB）才活，ub512 版 7604MiB 首请求 CUDA abort；方差 ±20% 由 CPU offload 抖动主导
# blob 即 Ollama 的 GGUF：21G Q4_K_M，停 ollama 侧同款模型再起，避免挤显存
# 0921 交叉检查 P2-5：只清 8080 端口占用者——原 pkill -f llama-server 会把 bge(18088)/bigbang(18085) 一起带走
_old=$(ss -ltnpH 'sport = :8080' 2>/dev/null | grep -oP 'pid=\K[0-9]+' | head -1)
if [ -n "$_old" ]; then kill "$_old" 2>/dev/null; sleep 3; fi
exec ~/bigdata/models/llamacpp/src-b10809/build-cuda/bin/llama-server \
  -m ~/bigdata/ollama/models/blobs/sha256-70d1a7f32ca0f563716c8c256628730b2912e56aaeb534d685d3a96e02704f88 \
  --host 127.0.0.1 --port 8080 -c 32768 -np 1 -ngl 99 -fa on \
  -ctk q8_0 -ctv q8_0 -b 1024 -ub 256 --jinja -t 8 --load-mode none \
  -ot 'blk\.([1-3][0-9]|40)\.ffn_.*_exps=CPU'
# 说明: -ot = 前 10 层专家(blk.0-9)进 GPU，blk.10-40 专家留 CPU；attention/norm 全 GPU
#       -b 1024 -ub 256 是 10 层不崩的必要条件（压运行时 compute buffer 峰值）
#       -np 1 单 slot 吃满 32k（默认 4 slot 会切成 4x8k 且多耗 buffer）
#       blk.40 是 MTP draft 层，llama.cpp 不加载属正常
