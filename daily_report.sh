#!/usr/bin/env bash
# 夜班日报（第 4 期 / 自主战场外围）：当天战果一眼复盘，落 run/daily_YYYYMMDD.md
# 用法: ./daily_report.sh        # 建议 cron 清晨跑一次；也可手动随时出报
# 口径（全部按 mtime = 今天 00:00 起）：
#   - 战报：~/lrn/attack_reports/*.md → 文件数、flag{ 总命中、[verified] 总数（如有）
#   - 灰线：run/gray_*.log 场次（run_gray.sh 每靶一 log）及其 flag{ 命中
#   - 尾部附：今日 run/*.log 的 flag{ 命中合计（主线 autoshot + 灰线全量进度日志口径）
# 技能回灌说明：战报由既有 harvest cron（flock /tmp/harvest.lock harvest_skill.py）自动回灌技能卡，
# 本日报不重复做，只在结尾提示
set -u
cd "$(dirname "$0")" || exit 1
RPT=~/lrn/attack_reports
RUNDIR=run; mkdir -p "$RUNDIR"
OUT="$RUNDIR/daily_$(date +%Y%m%d).md"
D=$(date '+%F')

# ---- 战报口径（attack_reports，按今日 mtime）----
n_rpt=0; n_flag=0; n_ver=0
while IFS= read -r f; do
  [ -n "$f" ] || continue
  n_rpt=$((n_rpt+1))
  n_flag=$((n_flag + $(grep -o 'flag{' "$f" 2>/dev/null | wc -l)))
  n_ver=$((n_ver + $(grep -o '\[verified\]' "$f" 2>/dev/null | wc -l)))
done < <(find "$RPT" -maxdepth 1 -name '*.md' -newermt "$D" 2>/dev/null)

# ---- 灰线口径（run/gray_*.log，run_gray.sh 每靶一 log）----
n_gray=0; g_flag=0
while IFS= read -r f; do
  [ -n "$f" ] || continue
  n_gray=$((n_gray+1))
  g_flag=$((g_flag + $(grep -o 'flag{' "$f" 2>/dev/null | wc -l)))
done < <(find "$RUNDIR" -maxdepth 1 -name 'gray_*.log' -newermt "$D" 2>/dev/null)

# ---- 进度日志口径：今日 run/*.log 里 flag{ 总命中（含主线与灰线 log）----
log_hits=$(find "$RUNDIR" -maxdepth 1 -name '*.log' -newermt "$D" -print0 2>/dev/null \
  | xargs -0 -r grep -ho 'flag{' 2>/dev/null | wc -l)

# ---- 落盘（简洁中文）----
{
  echo "# 夜班日报 $D"
  echo
  echo "- 战报文件：$n_rpt 份（~/lrn/attack_reports，按今日 mtime）"
  echo "- flag{ 总命中：$n_flag（战报口径）"
  echo "- [verified] 核验：$n_ver"
  echo "- 灰线（gray）：$n_gray 场，旗命中 $g_flag（run/gray_*.log）"
  echo
  echo "## 今日 run/*.log flag{ 命中合计"
  echo "- $log_hits"
  echo
  echo "> 已由 harvest cron 自动回灌技能卡"
} > "$OUT"
echo "[rpt] 日报落盘: $OUT"
cat "$OUT"
