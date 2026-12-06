#!/usr/bin/env bash
# 灰线扫靶器（第 4 期 / 自主战场外围，夜班无人值守）：7B 副引擎（Ollama qwen3:4b，纯 CPU）逐靶扫灰色清单
# 用法: ./run_gray.sh
#   夜班建议: nohup ./run_gray.sh > run/gray_main_$(date +%m%d_%H%M).log 2>&1 &
# 设计要点：
#   - 清单 gray_range.txt：每行一个靶 URL（# 后注释），本脚本逐行认领，跳过 # 与空行
#   - 引擎：ATTACK_ENGINES=http://127.0.0.1:11434/v1 指定引擎优先级（ollama 副线）；
#     同时 ENGINE=qwen QMODEL=qwen3:4b 让 run.sh 走 11434 自检通道，不碰 GPU bigbang(18085)——
#     灰线 CPU 跑与主线 GPU 跑互不挤兑显存（8G 铁律）
#   - 独立锁：slot=gray（补丁 55 per-slot 互斥），主线 bare 场在跑时 run.sh wait 排队接力（补丁 73）
#   - 11434 不通自动拉起：CUDA_VISIBLE_DEVICES=（强制 CPU）OLLAMA_HOST=127.0.0.1:11434 ollama serve，
#     nohup 挂后台，等 10s 重试一次，仍不通收工
#   - 单靶 timeout 20 分钟（CPU 慢模型防拖全场）；打完一靶 sleep 30 错峰再下一靶
#   - 幂等/断点重续铁律：靶断点 sess_qwen_gray_<靶>.json 在则自动传 resume，禁止从头开跑
#   - 战报文件名由 attack.py 自己生成（前缀无关）；本脚本侧每靶一 log：run/gray_<靶>_<时间>.log，
#     echo 一律标 [gray]，daily_report.sh 按 gray_*.log 统计灰线场次
set -u
cd "$(dirname "$0")" || exit 1
LIST="gray_range.txt"
[ -f "$LIST" ] || { echo "!! [gray] 无灰色靶清单: $(pwd)/$LIST"; exit 1; }
RUNDIR=run; mkdir -p "$RUNDIR"
OLM=http://127.0.0.1:11434
GMODEL="${GRAY_MODEL:-qwen3:4b}"

# ---- 副引擎自检 / 自动拉起（纯 CPU，不占显存）----
olm_up() { curl -s -o /dev/null --max-time 4 "$OLM/api/tags"; }
if ! olm_up; then
  echo "[gray] ollama(11434) 不在，强制 CPU 模式自动拉起（ollama serve）..."
  CUDA_VISIBLE_DEVICES= OLLAMA_HOST=127.0.0.1:11434 nohup ollama serve > /tmp/ollama_gray.log 2>&1 &
  sleep 10
  olm_up || { sleep 10; olm_up; } || { echo "!! [gray] 拉起失败（等 10s 重试 1 次仍不通），看 /tmp/ollama_gray.log"; exit 1; }
fi
# 模型不在直接收工：run.sh 自检也会逐靶拒发，别白烧 20 分钟/靶
curl -s --max-time 5 "$OLM/api/show" -d "{\"name\":\"$GMODEL\"}" | grep -q '"name"' \
  || { echo "!! [gray] ollama 无模型 $GMODEL，先拉: ollama pull $GMODEL"; exit 1; }
echo "[ok] [gray] 副引擎就绪: ollama(11434, CPU) + $GMODEL"

# ---- 逐靶扫清单 ----
total=$(grep -cvE '^[[:space:]]*(#|$)' "$LIST" || true)
i=0
while read -r raw; do
  case "$raw" in ''|'#'*) continue ;; esac
  url="${raw%%#*}"; url="${url//[[:space:]]/}"   # 去行内注释与空白
  [ -n "$url" ] || continue
  i=$((i+1))
  # 与 run.sh 同名规则（SESS = sess_${ENGINE}_${SLOT}_${NAME}.json，此处 engine=qwen slot=gray）
  name=$(printf '%s' "$url" | sed 's|https\?://||; s|[:/.]|_|g')
  sess="$RUNDIR/sess_qwen_gray_${name}.json"
  extra=""
  if [ -f "$sess" ]; then extra="resume"; echo "[gray] ($i/$total) 断点在，自动转 resume: ${sess##*/}"; fi
  log="$RUNDIR/gray_${name}_$(date +%m%d_%H%M).log"
  echo "== [gray] ($i/$total) → $url | FLAGS=2 slot=gray 引擎=ollama(CPU) | log: $log =="
  # </dev/null：关 run.sh 交互指令提示（无人值守不吃 read）；
  # wait：主线 bare 战场占用时阻塞排队接力而非拒发（补丁 73 夜班接力）；
  # 超时孤儿兜底：timeout 杀的是 run.sh，attack.py 若残留会被下一靶 slot 锁识别 → wait 排队
  # 或断点 45min 未动判僵尸自动清（run.sh 内置），无需人工干预
  FLAGS=2 ATTACK_ENGINES="$OLM/v1" ENGINE=qwen QMODEL="$GMODEL" \
    THINK_LOG=~/lrn/think_slot_gray.md \
    BUDGET=1150 timeout -k 30 1200 ./run.sh "$url" slot=gray $extra wait </dev/null 2>&1 | tee "$log"  # 0921r9 P3-3：BUDGET=1150 让内层 timeout 先于外层 1200 退——attack.py 收到 SIGTERM 走收尾写战报，不再变孤儿靠 slot 锁兜底
  rc=${PIPESTATUS[0]}
  flags=$(grep -c 'flag{' "$log" 2>/dev/null || true)
  echo "[gray] ($i/$total) 收兵 $url rc=$rc 旗命中=$flags（断点: ${sess##*/}）"
  [ "$i" -lt "$total" ] && sleep 30   # 错峰：最后一靶不再空等
done < "$LIST"
echo "== [gray] 清单扫完（$i/$total 靶）| 日报: ./daily_report.sh | 灰线战果按 gray_*.log 记 =="
exit 0
