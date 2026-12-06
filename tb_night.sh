#!/bin/bash
# 夜班一条龙（1031）：Terminal-Bench 2.1 首跑采样 14 题（纯 CLI，已排多模态雷）
# 冒烟=crack-7z-hash；串行跑，每题上限 90min；EXIT 记档；跑完汇总战报骨架
set -u
HARBOR=~/lrn/tb_venv/bin/harbor
export PYTHONPATH=~/lrn/ai
TASKS=~/lrn/tb21/tasks
LOG=/tmp/tb_night.log
: > $LOG

TASKS_LIST="crack-7z-hash extract-elf fix-git git-leak-recovery sqlite-db-truncate regex-log polyglot-c-py build-pmars log-summary-date-ranges password-recovery feal-differential-cryptanalysis sanitize-git-repo multi-source-data-merger make-mips-interpreter"

# 预拉镜像（daemon 已去 mirror 走 0dcloud 直连；失败重试一次，仍败跳过该题镜像记录在案）
for t in $TASKS_LIST; do
  img=$(grep -h '^docker_image' $TASKS/$t/task.toml 2>/dev/null | head -1 | sed 's/.*"\(.*\)".*/\1/')
  [ -z "$img" ] && continue
  if docker image inspect "$img" >/dev/null 2>&1; then continue; fi
  echo "=== [$(date '+%m-%d %H:%M:%S')] PULL $img ===" >> $LOG
  timeout 900 docker pull "$img" >/dev/null 2>&1 || timeout 900 docker pull "$img" >/dev/null 2>&1 \
    || echo "PULL_FAILED $t $img" >> $LOG
done
echo "=== [$(date '+%m-%d %H:%M:%S')] PREPULL_DONE ===" >> $LOG

for t in $TASKS_LIST; do
  echo "=== [$(date '+%m-%d %H:%M:%S')] START $t ===" >> $LOG
  timeout 5400 $HARBOR run -p $TASKS/$t --agent tb_bonsai:BonsaiTB \
    --agent-timeout-multiplier 3 >> $LOG 2>&1
  rc=$?
  echo "=== [$(date '+%m-%d %H:%M:%S')] EXIT=$rc $t ===" >> $LOG
  # 每题收尾清 compose 残留容器，防堆积
  docker ps -aq --filter "name=${t}__" | xargs -r docker rm -f >/dev/null 2>&1
done

# 汇总：从 harbor 输出行抓每题结果（格式次日人工核）
echo "=== SUMMARY ===" >> $LOG
grep -E '=== .* (START|EXIT)' $LOG >> $LOG.tmp 2>/dev/null
mv $LOG.tmp $LOG.sum 2>/dev/null
echo "NIGHT_DONE $(date '+%m-%d %H:%M:%S')" >> $LOG
