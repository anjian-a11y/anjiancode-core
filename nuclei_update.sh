#!/bin/bash
# nuclei 模板库每日更新（计划.txt 第三梯队 #9）
# 上游：topscoder/nuclei-wordfence-cve（经 gh-proxy.com，实测仍日更，2026-09 核实）
# 产物直接被 attack.py wp_vuln/nscan 实时 glob 消费，无需重建索引
set -u
REPO="$HOME/lrn/ai/rag_src/wp-nuclei"
LOG="$HOME/lrn/ai/run/nuclei_update.log"
mkdir -p "$(dirname "$LOG")"
{
  echo "=== $(date '+%F %T') start"
  cd "$REPO" || { echo "FATAL: repo missing"; exit 1; }
  # 0930 修：cron 无代理时 gh-proxy 直连间歇失败（同 sync_rag_src.sh 根因）——0dcloud 优先
  PX="http://127.0.0.1:17891"
  if curl -sf --max-time 5 -x "$PX" https://github.com -o /dev/null; then
    export https_proxy="$PX" http_proxy="$PX"
    git remote set-url origin https://github.com/topscoder/nuclei-wordfence-cve.git
  else
    unset https_proxy http_proxy
    git remote set-url origin https://gh-proxy.com/https://github.com/topscoder/nuclei-wordfence-cve.git
  fi
  # 纯只读镜像：fetch+reset 自愈（上游机器人提交可能重写历史，ff-only 会永久卡死）
  # 本地零改动（2026-09-20 核实），reset --hard 无数据风险
  if git fetch -q origin main 2>&1; then
    git reset -q --hard FETCH_HEAD
    n=$(find nuclei-templates -name '*.yaml' | wc -l)
    echo "OK: $(git log -1 --format='%h %ad %s' --date=short) templates=$n"
  else
    echo "UPDATE FAILED（网络），保持旧版继续可用"
  fi
} >> "$LOG" 2>&1
