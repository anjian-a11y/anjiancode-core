#!/bin/bash
# 安全 GPU 执行器：硬超时 + 跑前显存检查 + 只清理本次新起的进程。
# 用法: safe_gpu.sh <超时秒数> <命令...>
set -u
TMO="${1:?超时秒数}"; shift
BIN=~/lrn/llama-prism-src/build/bin
DEV=/sys/class/drm/card1/device
VRAM=$DEV/mem_info_vram_used
BUSY=$DEV/mem_busy_percent

vram_mib() { echo $(( $(cat "$VRAM" 2>/dev/null || echo 0) / 1024 / 1024 )); }

pre=$(vram_mib)
echo "[safe_gpu] 启动前 VRAM=${pre}MiB busy=$(cat $BUSY 2>/dev/null)% 超时=${TMO}s"
if [ "$pre" -gt 3000 ]; then
  echo "[safe_gpu] 拒绝启动：显存已有 ${pre}MiB 被占用，先查是谁。" >&2
  exit 9
fi

# 只记录本次运行前已存在的 llama 进程，事后只杀新增的
BEFORE=$(ps -eo pid= -o comm= | awk '$2 ~ /^llama-/ {print $1}' | tr '\n' ' ')

timeout -k 5 "$TMO" env \
  HOME=~ USER=anjian \
  LD_LIBRARY_PATH="$BIN:/opt/rocm-7.2.4/lib" \
  PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
  "$@"
rc=$?
echo "[safe_gpu] 退出码=$rc $([ $rc -eq 124 ] && echo '(超时被杀)')"

sleep 3
echo "[safe_gpu] 结束后 VRAM=$(vram_mib)MiB busy=$(cat $BUSY 2>/dev/null)%"

NEW=""
for p in $(ps -eo pid= -o comm= | awk '$2 ~ /^llama-/ {print $1}'); do
  case " $BEFORE " in *" $p "*) ;; *) NEW="$NEW $p";; esac
done
if [ -n "$NEW" ]; then
  echo "[safe_gpu] 本次残留进程，强制清理:$NEW"
  kill -9 $NEW 2>/dev/null
else
  echo "[safe_gpu] 无新增残留进程"
fi
exit $rc
