#!/bin/bash
# bge-m3 embed 专用裸 llama-server（2026-09-19；0925 改 CPU 常驻）
# 教训：/usr/lib/ollama/llama-server 是动态链接 stub，CUDA 支持在外挂库 libggml-cuda.so
#       必须带 GGML_BACKEND_PATH + LD_LIBRARY_PATH（与 llamasrv_bigbang_q4km.sh 同款），
#       否则静默回落 CPU（1.4 片/s，19 小时级别）；GPU 实测 43 片/s
# 端口 18088（0921r7 P0-2 从 18086 挪来，与 qwen35b 错开），OpenAI 格式 /v1/embeddings（rag_vec.py 自动优先走此端点）
# 独立常驻不依赖 ollama serve（ollama spawn runner 的 env 链断，CPU 陷阱）
# 0925 定档 CPU 常驻：BigBang 常驻吃 7.5G 显存后剩额 <577MB，-ngl 99 起 bge 必 cudaMalloc OOM 当场死；
# CPU 实测单条嵌入 46ms（打靶每轮 1 次检索无感）。批量入库（1.4 片/s）要快时：停 BigBang 后临时 -ngl 99 跑
# 0925 下午：cpu 常驻态实战崩过一次（段错误，gdb 回溯实锤）——裸 exec 崩了战场 hint 通道整场瞎。
# 看门狗循环：退出 2s 自动重拉（模型加载 ~2s，攻击侧 attack.py 检索自带 try 兜底，重启窗口无害）
B=~/bigdata/ollama/models/blobs/sha256-daec91ffb5dd0c27411bd71f29932917c49cf529a641d0168496c3a501e3062c
while true; do
  # 0925 下午修：CPU 常驻就彻底不带 CUDA 后端（stub 无 GGML_BACKEND_PATH=纯 CPU）——
  # 带着三件套 -ngl 0 也会 init CUDA，BigBang 占满 8G 时 cuda context abort(code 134) 循环崩
  CUDA_VISIBLE_DEVICES=-1 \
  /usr/lib/ollama/llama-server \
    -m "$B" --host 127.0.0.1 --port 18088 \
    --embeddings --pooling last -ngl 0 -c 8192 -b 4096 -ub 4096 \
    -fa on --no-webui
  echo "[watchdog] bge llama-server 退出(code=$?)，2s 后重拉 $(date '+%H:%M:%S')" >&2
  sleep 2
done
