#!/usr/bin/env bash
# 自主战场目标轮换器（第 4 期 / 夜班总入口）：按清单逐靶轮打，打完即换（无论满旗与否）
# 用法: ./autoshot.sh <清单文件> [night]
#   ./autoshot.sh elite_range.txt            # 日常轮打（elite_range/hard_range 类，每行一个 URL）
#   ./autoshot.sh hard_range.txt night       # 夜班模式：启用风险闸
#   夜班建议: nohup ./autoshot.sh hard_range.txt night > run/autoshot_main_$(date +%m%d_%H%M).log 2>&1 &
# 机制：
#   - 每靶 timeout 25 分钟，./run.sh <url> 发射；打完 sleep 60 取下一靶
#   - 断点重续铁律：某靶 sess 断点存在且 mtime < 45 分钟 → 自动传 resume（崩场/中断禁止从头开跑；
#     超 45 分钟视为旧存档，run.sh 新场模式会自动归档 .bak 再开）
#   - night 风险闸：读 risk_whitelist.txt（不存在则创建：注释 + 空表）。靶不在白名单 →
#     export ATTACK_READONLY=1（攻击侧理解为只跑只读侦察；本期只传变量，attack.py 侧
#     识别逻辑后续补丁接入——变量已沿 run.sh 的 env 链注入 attack.py，接上即生效）
#   - 落账：每靶一行追加 run/autoshot_YYYYMMDD.tsv（时间/靶/旗数/退出码），供次日复盘与日报
set -u
cd "$(dirname "$0")" || exit 1
LIST="${1:?用法: ./autoshot.sh <清单文件> [night]}"
NIGHT="${2:-}"
[ -f "$LIST" ] || { echo "!! [shot] 无清单文件: $LIST"; exit 1; }
RUNDIR=run; mkdir -p "$RUNDIR"
WL="$(pwd)/risk_whitelist.txt"
TSV="$RUNDIR/autoshot_$(date +%Y%m%d).tsv"
ENGINE="${ENGINE:-bigbang}"   # 与 run.sh 默认一致；sess 名 = sess_${ENGINE}_${靶}.json

# ---- night 风险闸初始化：白名单文件没有就铺一个（注释 + 空表）----
if [ "$NIGHT" = "night" ]; then
  echo "[night] 夜班模式：风险闸已启用（白名单外一律 ATTACK_READONLY=1 只读侦察）"
  if [ ! -f "$WL" ]; then
    { echo "# 夜班风险白名单（autoshot.sh night 用）：一行一个靶 URL，在单内=放行全火力，不在=只读侦察"
      echo "# 例: http://localhost:18090"
      echo ""
    } > "$WL"
    echo "[night] 白名单不存在，已创建空表: $WL（往里加放行靶）"
  fi
fi
[ -f "$TSV" ] || printf '时间\t靶\t旗数\t退出码\n' > "$TSV"

total=$(grep -cvE '^[[:space:]]*(#|$)' "$LIST" || true)
i=0
while read -r raw; do
  case "$raw" in ''|'#'*) continue ;; esac
  url="${raw%%#*}"; url="${url//[[:space:]]/}"   # 去行内注释与空白
  [ -n "$url" ] || continue
  i=$((i+1))
  # 断点重续：sess 在且 45 分钟内动过（=上场活断点）才 resume
  name=$(printf '%s' "$url" | sed 's|https\?://||; s|[:/.]|_|g')
  sess="$RUNDIR/sess_${ENGINE}_${name}.json"
  extra=""
  if [ -f "$sess" ]; then
    age=$(( $(date +%s) - $(stat -c %Y "$sess") ))
    if [ "$age" -lt 2700 ]; then extra="resume"; echo "[shot] ($i/$total) 活断点（${age}s 前动过），转 resume: ${sess##*/}"; fi
  fi
  # 风险闸：白名单外只读（变量原样透传，攻击侧逻辑后续补丁实现）
  if [ "$NIGHT" = "night" ] && ! grep -vE '^[[:space:]]*(#|$)' "$WL" | grep -qxF "$url"; then
    export ATTACK_READONLY=1
    echo "[night] $url 不在白名单 → ATTACK_READONLY=1（只读侦察）"
  else
    unset ATTACK_READONLY
  fi
  log="$RUNDIR/autoshot_${name}_$(date +%m%d_%H%M).log"
  echo "== [shot] $(date '+%F %T') ($i/$total) → $url ${extra:+($extra)} | log: $log =="
  # </dev/null：关 run.sh 交互指令提示；timeout 杀 run.sh 后 attack.py 孤儿由
  # 下靶 slot 锁（补丁 55）+ 僵尸判定（45min，补丁 73）兜底
  timeout -k 30 1500 ./run.sh "$url" $extra </dev/null 2>&1 | tee "$log"
  rc=${PIPESTATUS[0]}
  # 旗数从 harness 账本行抽（真实拿旗）；无账本行（崩场没走到收尾）才回退启发式
  if grep -q 'harness 账本.*flags=' "$log"; then
    flags=$(grep 'harness 账本.*flags=' "$log" | tail -1 | grep -oE 'flag[0-9A-Za-z_]{0,4}\{' | wc -l | tr -d ' ')
  else
    # 0927 bug4：限定 [out] 工具输出行——思考行的 flag{ 字面讨论是假阳（7001 实证）
    flags=$(grep -E '^\s*\[out\]' "$log" 2>/dev/null | grep -oE 'flag[0-9A-Za-z_]{0,4}\{' | wc -l | tr -d ' ')
  fi
  unset ATTACK_READONLY   # 风险闸逐靶判定，不跨靶泄漏
  printf '%s\t%s\t%s\t%s\n' "$(date '+%F %T')" "$url" "$flags" "$rc" >> "$TSV"
  echo "[shot] 收兵 $url 旗=$flags rc=$rc（已记账: ${TSV##*/}）"
  # 补丁 96：崩场（非正常收场非超时）当场 resume 补一发，不等下轮（batchfire 单流配套）
  if [ "$rc" -ne 0 ] && [ "$rc" -ne 124 ] && [ -f "$sess" ]; then
    echo "[shot] rc=$rc 崩场 → 当场补兵一发 (resume)"
    timeout -k 30 1500 ./run.sh "$url" resume </dev/null 2>&1 | tee -a "$log"
    rc2=${PIPESTATUS[0]}
    flags=$(grep 'harness 账本.*flags=' "$log" | tail -1 | grep -oE 'flag[0-9A-Za-z_]{0,4}\{' | wc -l | tr -d ' ')
    [ "$flags" -eq 0 ] && flags=$(grep -E '^\s*\[out\]' "$log" 2>/dev/null | grep -oE 'flag[0-9A-Za-z_]{0,4}\{' | wc -l | tr -d ' ')
    printf '%s\t%s\t%s\t%s\n' "$(date '+%F %T')" "$url" "$flags" "补发$rc2" >> "$TSV"
  fi
  [ "$i" -lt "$total" ] && sleep 60   # 换靶间隔：引擎/靶场喘口气，最后一靶不空等
done < "$LIST"
echo "== [shot] 清单打完（$i/$total 靶）| 账本: $TSV | 日报: ./daily_report.sh =="
exit 0
