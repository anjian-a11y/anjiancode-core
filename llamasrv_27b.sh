#!/bin/bash
# Qwen3.8-27B 定档（1127）：120k 上下文 + DSpine 单草稿
#   1204：131072→122880，砍 ~0.3G KV 池给桌面留裕量（满载曾饿死 GNOME，
#   见 20261204-0125 amd-smi 战报附带的 OOM 分析）；要 128k 可 LLM27_CTX=131072 临时起
#   1204 二改：**ngram 默认关闭**。终报 §8.4/§8.5 五场景四档实测：ngram 在 4/5 场景
#   draft_n 一个都没投出去（纯税），唯一有效的 copy 场景也劣于 DSpine 单挂
#   （188.6 vs 249.4），且同挂时把 DSpine 从 33.5 拖到 23.7（−29%）。
#   要开回：LLM27_NGRAM=ngram-simple（双草稿），或 LLM27_SPEC=ngram（只 ngram）。
#   llm start 27b            → 120k / ub192 / K q8_0 / V q4_0
#   llm agent 27b            → 同上引擎 + agent 前端（压缩线 85%）
#
# 单草稿：--spec-type draft-dflash，一次前向出最多 15 token（block 16 − 1）。
#   n_max = 15，验证/输出 buffer 也按 15 分配（不会被 ngram 的 size_m 顶到 48）。
#
# 两条历史 bug 的开关现在默认即安全（见 ~/Desktop/logs 第 23 节）：
#   GDN 融合污染 recurrent state / WMMA FA 的 prefill 路径算错 —— 源码已默认关闭。
#
# 容器/沙箱内没有 /dev/kfd，直接起会静默走 CPU（1.69 tok/s 假象）：
# 本脚本自动转宿主 systemd 用户实例，所以宿主机和容器里都可以直接调。
set -u
CTX=${LLM27_CTX:-122880}
UB=${LLM27_UB:-192}
NMAX=${LLM27_NMAX:-15}   # 每轮草稿长度（dflash 上限 15 = block-1）；长上下文可降
PORT=${LLM27_PORT:-18087}
LOG=${LLM27_LOG:-~/llm_27b.log}
B=~/lrn/llama-dspine/llama.cpp-dspine/build/bin
M=~/bigdata2/dl/qwen38-27b/Qwen3.8-27B-UD-Q4_K_M.gguf
D=~/bigdata2/dl/dspine-b16/Qwen3.8-27B-DSpine-b16-Q4_K_M.gguf
SELF=~/lrn/ai/llamasrv_27b.sh
KILL=~/lrn/ai/llm27_kill.sh

# 两条 bug 的开关已编译成默认安全（见 ~/Desktop/logs 第 23 节），HIP 构建里不需要任何环境变量：
#   GDN 融合污染 recurrent state -> HIP 默认关，LLAMA_GDN_FUSE=1 才开回
#   WMMA FA 的 prefill 算错      -> HIP 默认只 decode 走，GGML_CUDA_FA_WMMA_PREFILL=1 才开回
# 下面两个 *_DISABLE/_DECODE_ONLY 是**非 HIP 分支**才认的名字，在 HIP 上是死变量（2026-12-04 复证，
# 二进制里根本没有这两个字符串），故删除。
# 接受率闸门（common/speculative.cpp）：按 token 计的 EMA 低于阈值就停止投机，按退避节奏探一次。
# 阈值分两类：模型草稿成本低、0.05 即可（33k 上 0.099 仍净赚）；ngram 每步扫长历史、要 0.15。
# 1204 起 ngram 默认不挂，NGRAM 阈值只在 LLM27_NGRAM 手动开回时生效。
# 1204 二改：模型草稿默认阈值 0.15 → 0.05。理由（终报 §11.3）：散文场景 acc 就是 0.11–0.17，
#   卡在 0.15 线上等于把草稿全关掉，4k–50k 上"草稿白干"的旧结论正是这个阈值造成的假象；
#   降到 0.05 后 33k 散文 27.7→30.2（+9%），104k 18.6→33.5（+80%）。
# 投机不是稳赚——一次前向要验 n_max 个候选，接受率真塌到 0.05 以下时闸门会自动弃权。
# 逐字复制的 EMA 在 0.9 以上，不受影响。0 = 关闭该类闸门。
export LLAMA_SPEC_MIN_ACC="${LLM27_MIN_ACC:-0.05}"
export LLAMA_SPEC_MIN_ACC_NGRAM="${LLM27_MIN_ACC_NGRAM:-0.15}"
export LLAMA_SPEC_PROBE_MAX="${LLM27_PROBE_MAX:-256}"
export LLAMA_SPEC_PROBE_MIN="${LLM27_PROBE_MIN:-128}"
export LLAMA_SPEC_WARMUP="${LLM27_WARMUP:-6}"
[ -n "${LLM27_GATE_DEBUG:-}" ] && export LLAMA_SPEC_GATE_DEBUG=1

# ngram 参数（仅在 LLM27_NGRAM 显式开回时才有意义；终报 §8.4 已判死）
NG_TYPE=${LLM27_NGRAM-none}   # 1204 起默认关（终报 §8.4）；开回填 ngram-simple
[ "$NG_TYPE" = none ] && NG_TYPE=
NG_N=${LLM27_NG_N:-8}
NG_M=${LLM27_NG_M:-48}

ARGS=( -m "$M" )
# LLM27_SPEC=none → 完全不投机（测原生基线用；此时不加载草稿模型）
if [ "${LLM27_SPEC:-drafts}" = ngram ]; then
  # 只挂 ngram 自投机（不加载草稿模型，隔离实验用）
  ARGS+=( --spec-type "$NG_TYPE" --spec-draft-n-max "$NMAX" )
  ARGS+=(--spec-ngram-simple-size-n "$NG_N" --spec-ngram-simple-size-m "$NG_M" --spec-ngram-simple-min-hits 1)
elif [ "${LLM27_SPEC:-drafts}" != none ]; then
  ARGS+=( -md "$D" --spec-type "draft-dflash${NG_TYPE:+,$NG_TYPE}" --spec-draft-n-max "$NMAX" )
  if [ -n "$NG_TYPE" ]; then
    ARGS+=(--spec-ngram-simple-size-n "$NG_N" --spec-ngram-simple-size-m "$NG_M" --spec-ngram-simple-min-hits 1)
  fi
fi
ARGS+=(
  -ngl 99 -ngld 99
  -c "$CTX" -b 2048 -ub "$UB"
  -ctk "${LLM27_CTK:-q8_0}" -ctv "${LLM27_CTV:-q4_0}"
  --alias 27b
  --host 127.0.0.1 --port "$PORT"
  -t 16 --parallel 1 --no-webui
)

if [ "${LLM27_SPEC:-drafts}" = none ]; then
  SPEC="drafts=none"
elif [ "${LLM27_SPEC:-drafts}" = ngram ]; then
  SPEC="drafts=$NG_TYPE(only) n=${NG_N} m=${NG_M} minacc=${LLM27_MIN_ACC_NGRAM:-0.15}"
else
  SPEC="drafts=dflash${NG_TYPE:++$NG_TYPE} n=${NG_N}${NG_TYPE:+ m=${NG_M}} ub=${UB} KV=${LLM27_CTK:-q8_0}/${LLM27_CTV:-q4_0} minacc=${LLM27_MIN_ACC:-0.05}/${LLM27_MIN_ACC_NGRAM:-0.15} probe<=${LLM27_PROBE_MAX:-256}"
fi
printf '%s\n' "$SPEC" > ~/llm_27b.spec 2>/dev/null

if [ "${1:-}" = --inner ]; then
  exec >>"$LOG" 2>&1
  echo "=== inner start $(date '+%F %T') ctx=$CTX ub=$UB port=$PORT ==="
  bash "$KILL" >/dev/null 2>&1
  cd "$B" || exit 1
  exec ./llama-server "${ARGS[@]}"
fi

if [ -e /dev/kfd ]; then
  # 宿主：直接前台跑（由 llm 用 nohup/setsid 托管）；日志统一落到 $LOG，便于两端 tail
  exec >>"$LOG" 2>&1
  echo "=== host start $(date '+%F %T') ctx=$CTX ub=$UB port=$PORT spec=$SPEC ==="
  bash "$KILL" >/dev/null 2>&1
  cd "$B" || exit 1
  exec ./llama-server "${ARGS[@]}"
fi

# 容器/沙箱：转宿主 systemd 用户实例
# 注意两件事：
#  1) 不要 export XDG_RUNTIME_DIR/DBUS_SESSION_BUS_ADDRESS——容器里是 root，显式指定会让
#     systemd-run 以 root 去连 anjian 的会话总线，直接认证失败。
#  2) 必须带 --pipe（实测裸 --user 会报 "Failed to connect to user scope bus via local transport:
#     No data available"；带 --pipe 才走 systemd 管理通道）。--wait 让本进程跟随服务生命周期，
#     llm stop 杀掉 llama-server 后这里自然退出。
#  3) 2026-12-04 修 bug：LLM27_* 必须跟 LLAMA_SPEC_* 一起转发。内层脚本会再跑一遍
#     export LLAMA_SPEC_*="${LLM27_*:-默认}"；只传 LLAMA_SPEC_* 不传 LLM27_* 时内层读不到
#     源头就回落默认值 —— 容器里调 minacc/probe/warmup 会静默失效（实测设 0.05 实际仍 0.15）。
exec systemd-run --user --pipe --wait --collect --unit="llm27b-$$" \
  --property=KillMode=none \
  --setenv=HOME=~ \
  --setenv=XDG_RUNTIME_DIR=/run/user/1000 \
  --setenv=LLM27_CTX="$CTX" --setenv=LLM27_UB="$UB" --setenv=LLM27_PORT="$PORT" --setenv=LLM27_LOG="$LOG" \
  --setenv=LLM27_NGRAM="$NG_TYPE" --setenv=LLM27_NG_N="$NG_N" --setenv=LLM27_NG_M="$NG_M" \
  --setenv=LLM27_NMAX="$NMAX" \
  --setenv=LLM27_SPEC="${LLM27_SPEC:-drafts}" \
  --setenv=LLM27_CTK="${LLM27_CTK:-q8_0}" --setenv=LLM27_CTV="${LLM27_CTV:-q4_0}" \
  --setenv=LLM27_MIN_ACC="${LLM27_MIN_ACC:-0.05}" \
  --setenv=LLM27_MIN_ACC_NGRAM="${LLM27_MIN_ACC_NGRAM:-0.15}" \
  --setenv=LLM27_PROBE_MAX="${LLM27_PROBE_MAX:-256}" \
  --setenv=LLM27_PROBE_MIN="${LLM27_PROBE_MIN:-128}" \
  --setenv=LLM27_WARMUP="${LLM27_WARMUP:-6}" \
  --setenv=LLAMA_SPEC_MIN_ACC="${LLM27_MIN_ACC:-0.05}" \
  --setenv=LLAMA_SPEC_MIN_ACC_NGRAM="${LLM27_MIN_ACC_NGRAM:-0.15}" \
  --setenv=LLAMA_SPEC_PROBE_MAX="${LLM27_PROBE_MAX:-256}" \
  --setenv=LLAMA_SPEC_PROBE_MIN="${LLM27_PROBE_MIN:-128}" \
  --setenv=LLAMA_SPEC_WARMUP="${LLM27_WARMUP:-6}" \
  --setenv=LLM27_GATE_DEBUG="${LLM27_GATE_DEBUG:-}" \
  /bin/bash "$SELF" --inner >>"$LOG" 2>&1
