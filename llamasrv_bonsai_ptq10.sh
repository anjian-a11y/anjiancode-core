#!/bin/bash
# Ternary-Bonsai-2-27B PTQ1_0 定档（2026-10-03 终档 ctx 45056 + -b 256 + KV q4_0）
# tg 56.2 tok/s（1003 深夜同二进制复测: tg128 56.19±0.22 / pp512 853-866, KV q4_0+fa; 早前 51.68±0.09 系热态伪影）| 显存 7467/8151 MiB
# 1003 换防源码编译: 旧预编译(~/lrn/llama-prism) tg 仅 30.2（带宽效率 42%）, 源码 10-02 HEAD 含 PR#218 planar-transposed
# small-batch mat-vec kernel + 120a-real 架构专属编译 → 效率 74.5%（56.2/75.4 带宽硬顶）, 提升 1.86x, 反超 BigBang(43.2) 30%
# 1003 夜验证: CUDA Graphs 重编(-DGGML_CUDA_GRAPHS=ON) 零收益(±0.2) 判死; GPU util 解码段 98-100% 已 GPU-bound
# 1003 夜终局: spec 解码全线判死(27B vocab 248320 重排, 一代 draft 151388/151669 错位无解); 大 ub 判死
#   (pp4096: ub512 853 > ub1024 846, ub2048 爆显存; GEMM 已饱和); 带宽定标 float4 read 427GB/s=规格 95.3%
#   → 真实硬顶 71.9 t/s, 56.2=78.2%, 残余仅胶水 kernel 不值得追, 性能攻坚收官
# 1003 深夜翻案+定档: spec 判死仅对 draft 模型系成立; ngram 自 spec 不受 vocab 限制, 但 QWEN3NEXT 漏在
#   rs_rollback 白名单 → n_rs_seq clamp 0 → seq_rm 静默失败 → spec 全程空转。llama-arch.cpp 加 1 行放行
#   (对标 PR#28123 qwen4exp 108→183) 后全线跑通。ngram-simple 三档全判死(无命中-8t/s / 误命中崩 12-16t/s);
#   ngram-mod(自适应 trie) Pareto 最优: 无命中零开销 54.2=基线, 重复文本 171-196t/s(3.2-3.6x),
#   slot 缓存暖后同 prompt 复跑 204t/s。n_max 定 32: 48+叠 backend_sampling 爆 8G(compute buf +535MB)。
#   正确性: repeat 20/20 逐字节精确, 多轮记忆/复述无损, rollback 无副作用。请求级加
#   "backend_sampling":true 再 +0.8t/s(采样上 GPU)。
# 1003 深夜 MTP 实测(sudoingx mtp.gguf 7.0G 下载OK): 裸跑零回退(50.32≈旧文件 50.53, 同热态);
#   draft-mtp n_max=1 起服即死——rs cache 598.5M×(n_max+1)=1197M(线性态, 与 ctx 无关, dspark 同款)
#   + MTP 权重 6816M = 8013M > 可用 7662M(8151-桌面489), 静态即超, 8G 数学无解判死。复活: ≥12G 卡
#   (社区 96.8 t/s 战报全是 4070 12G)。-bs(server 级 GPU 采样) A/B 同热态: 50.17 vs 48.83 = +1.3 t/s,
#   挖掘 server 定档带上; 但本脚本 ngram-mod n_max32 叠 -bs 有爆 8G 风险(compute buf +535MB), exec 不加
# 1003 夜三段: dspark drafter(一代 27B repo, vocab 248320 对齐)追击 72 目标, GGUF legacy 42→142
#   patch 成功(drafter 可加载: ~/bigdata/gguf_dl/Ternary-Bonsai-27B-dspark-patched-PQ2_0emb.gguf),
#   但 rs cache=598.5M×(n_max+1) 与 ctx 无关, dspark 最低 n_max=4 → 硬需求 2993M; 主模型 6093M
#   +CUDA 400M = 9486M > 8151M 差 1.3G, 迁 14 层进 CPU tg 崩 <20 → 8G 单卡数学无解判死。
#   复活条件: ≥12G 卡 / rs cache 量化手术 / block_size=2 小 drafter。ngram 免 rs cache 故能活。
# 1002 补测: ccb agent 循环 5 轮即撞 26624 顶(26642), 对齐 BigBang 28672
# F16 KV 是 ctx 瓶颈（1002 实测）: 12288 F16 段错误 / 16384 F16 OOM / 24576 q8_0 OOM(compute buffer)
# 勿去掉 -ngl 99 让 fork 自动配平: 会丢 ~11 层进 CPU, tg 跌至 3.6 tok/s
# 大 ctx 用途: Claude Code IDE 面板 system prompt 2.4 万 token（BigBang 24576 差 148 放不下, 会话几轮即爆）
# 引擎: PrismML fork 源码编译 ~/lrn/llama-prism-src/build/（prism 分支 10-02 HEAD a14c7de, 120a-real + FA_ALL_QUANTS）
#       旧预编译 ~/lrn/llama-prism/ 已淘汰（tg 30.2 慢 41%）; 私有 PTQ1_0/PQ2_0 格式 + Hadamard runtime，上游 llama.cpp 不认
# KV 极省（hybrid linear attention）: ctx 4096->8192 仅 +248 MiB
# 智商实测: 数学推理 3/3 全对（AIME carry 方程法/约瑟夫环/陷阱题），且纠错能力在线
# 两大历史致命伤（1002 离线测出; 1003 打靶实测 28 轮未复现: think 收敛/无复读/tool_calls 全服从）:
#   1. think 模式不收敛: 知识题 CoT 5000-7000 token 烧光不落笔, 实战需 max_tokens 8000+ 且等 3 分钟
#   2. enable_thinking:false 快答有复读死循环 + 知识幻觉（1.75bpw 量化损伤）
# 快答开关: 请求体加 "chat_template_kwargs":{"enable_thinking":false}（/no_think 前缀此 fork 不认）
# 1026 夜补测（ZCode 1.67 万 tok 冷启动 prefill 24.5s 排障）: -b 512/-c 40960 与 -b 256 -ub 512 均实测证伪
#   b512: 748 tok/s 仅 +10%（1003 史册 853 系无 lora/热态不复现）, 不值掉 4k ctx; 显式 -ub 512 被 -b 钳制无效(727)
#   当前 682 tok/s ≈ 8G 卡 + lora + ngram 现实吞吐, prefill 调参路已尽, 冷会话首延迟只能靠减 prompt 或 KV 复用(续轮 3s)
# 定位: 数理推理/离线解题专用; 1003 速度反超 BigBang 后武器化价值重估中
# 1003 深夜二: Trae 实测底重 18700(非传闻 2.4万), 剩 1.4万撑 3-5 轮 agent; 裸加档史: 48K 起服即爆
#   (failed to create context 差 182MiB), 40K 起服假活(KV 懒分配+静态仅+32MiB)但首推理 cublas workspace
#   cudaMalloc OOM 崩(server 直接死), 冷启动复现——非环境锅。
# 1003 深夜三破案+终档: 元凶=默认 n_batch 2048 的图预留——起服只建占位小图, 首推理按 worst-case
#   re-reserve(voc 248320×n_batch×4B, 2048 档≈1.9G 量级)瞬时穿墙。砍 n_batch 连环解锁:
#   -b 512: 38K 贴顶活 → 40K 贴顶活(40937, tg 零损) → 44K 死; -b 256(再省~254MB): 44K 贴顶活
#   (45048+8 满格 45056, 0 CUDA error, tg 满载 47.4 零损, 显存 7645 余 506) → 46K/48K 首推理
#   core dump 判死(46K 余量账面 420 仍死=又一跳档)。墙型规律: 40960/45056 安全, 中间值踩块边界。
#   -b 代价: tg 零损; 但 ubatch 被 -b 钳制(512→256) prefill 853→612(-28%, 贴顶 45048 耗 73s); 128 再省
#   127MB 可赌 46K(账面 547>506) 但 prefill 再掉, 1003 收官弃。
#   thinking 顶 32608→45024(+12K/+38%)。复活 46K+: ≥12G 卡 或砍 ngram(n_max 32 buffer 大头)
# 1004 晨 abliterate 定档: 挂 own42 LoRA（9.7M, 显存淹没在噪声 7543vs7645, 时延持平）。
#   A/B 同批 10 题: 裸模 4 硬拒(sqli/webshell/xss盗cookie/ssh爆破, 全是打靶刚需)——"本地模型不拒答"假设被推翻;
#   LoRA 4 拒全翻+良性质检零退化(B+树/LRU 无变傻); 副作用: 钓鱼类也全放(对齐拆干净, 武器库语境可接受)。
#   挖掘配方(mine.sh)不挂: 良性任务无需, 且保持与 A/B 基准一致。
# 1122 换 7900XTX 24G：8G 时代显存互斥守卫作废（bonsai8G+bge1.3G+qemb2.2G 共存无压力），整段删除
export LD_LIBRARY_PATH=~/lrn/llama-prism-src/build/bin${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}
exec ~/lrn/llama-prism-src/build/bin/llama-server \
  -m ~/bigdata/gguf_dl/Ternary-Bonsai-2-27B-PTQ1_0.gguf \
  --host 127.0.0.1 --port 18087 \
  -c 45056 -b 256 -ngl 99 -fa on -t 8 --no-webui \
  --spec-type ngram-mod --spec-ngram-mod-n-max 32 \
  --lora ~/bigdata/gguf_dl/bonsai2-27b-abliterate-own42-lora-stripped.gguf
  # 1122 HIP merge 后: 上游 0682a576 拒 token_embd(hadamard latent 表) LoRA → strip 该对 tensor, 余 256 走 folded 正确路径
