#!/bin/bash
# Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed 定档（1201 扫参：链式+n3+bs = 106.5 Fibonacci/101.9 代码/113.9 数学）
# 甜点 n_max=3：n1 90.8 / n2 104.4 / n3 103.9 / n4 96.4 / n6 84.0——draft 每步 host lookup 成本线性涨 > 多吃 token 收益
# LLAMA_MTP_CHAIN=1 必配 --parallel 1（n_slots>1 引擎自动判死链式："chained drafts off: more than one sequence"）
# 请求级 "backend_sampling":true 再 +1.1 t/s（agent 端请求体自带）——8G 时代爆险在 24G 失效
# 1126 换 7900XTX 24G：8G 时代显存互斥守卫作废（权重 7.5G 驻留后富余大）；史册 PTQ1_0 档是 5060-8G 数据勿直搬
# 1202 ctx 16384→262144 拉满：16k 档 agent 结构性熔断（COMPACT_AT=13926 距免死段地板
# 仅 ~4k，s1202-004327 实证压缩池 141 条仍压不动、saved<1500 三连击熔断后 400→hard
# 循环 1 turn/秒空烧）。GGUF 实测：qwen35 arch 原生 context_length=262144（rope base
# 1e7、无 SWA 纯 full attn），head_dim=256 KV f16≈260KiB/tok——262k 全 f16 要 65G，配
# kv q4_0（÷4≈16.6G；权重 7G+KV+draft+buffer≈23.6G 顶线实测；若 OOM 退 196608）
export LD_LIBRARY_PATH=~/lrn/llama-prism-src/build/bin${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}
export LLAMA_MTP_CHAIN=1
exec ~/lrn/llama-prism-src/build/bin/llama-server \
  -m ~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf \
  --host 127.0.0.1 --port 18099 \
  -c 262144 -b 256 -ngl 99 -fa on -t 8 --no-webui \
  --cache-type-k q4_0 --cache-type-v q4_0 \
  --parallel 1 \
  --spec-type draft-mtp --spec-draft-n-max 3
