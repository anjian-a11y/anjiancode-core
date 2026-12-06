#!/bin/bash
# Ternary-Bonsai-2-27B PTQ1_0 挖掘配方（2026-10-03 定档, 与 chat 终档 llamasrv_bonsai_ptq10.sh 并列）
# 配方: bare(无 ngram——挖掘代码零重复, spec 纯开销, 省 535MB buffer) + -b 512(挖掘=mine.py 多
#   worker 并发拼批 prefill, ubatch 512 档 853 vs 256 档 612 = +39%) + ctx 45056(懒分配, 45K
#   unified 池解锁 workers 3→5: 5 并发 × ~6K/req = 30K < 45K; 旧 32K 池 4 并发曾爆)
# 1003 实测: gate1=200 / 0 CUDA error / tg 三连 48.8-49.4 / 显存 7664 余 487
# 1003 深夜 A/B 判死再翻案: 同段 redis 132 块 ×5w 两配置逐点重合(b512 515s vs 默认b2048 514s,
#   20块点 88/90s)——-b 512 不伤多流拼批, "旧无-b 档 18/min 更快"系块组成差异(memcached 块小
#   redis 块大), 非引擎退化; 库间实速带宽 13-18 blocks/min, 战报 22-25 系短窗高估已修正
# -bs 判死: bare+b512 叠 -bs 首推理 cublas OOM core dump(开销 ~700MB 级 >> +1.3 t/s 收益);
#   且 b512 全量跳档 ~1G(非线性, 非仅 voc×Δn_batch×4B 线性账)——46K 死时同机理
# ngram+bs 叠加爆 8G(+535MB) 故 chat 档不带 bs、挖掘档不带 ngram——两配方互斥分工
export LD_LIBRARY_PATH=~/lrn/llama-prism-src/build/bin${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}
exec ~/lrn/llama-prism-src/build/bin/llama-server \
  -m ~/bigdata/gguf_dl/Ternary-Bonsai-2-27B-PTQ1_0.gguf \
  --host 127.0.0.1 --port 18087 \
  -c 45056 -b 512 -ngl 99 -fa on -t 8 --no-webui -ctk q4_0 -ctv q4_0
