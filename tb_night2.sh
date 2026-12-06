#!/bin/bash
# 夜班补跑车（1031）：等主批（tb_night.sh）退出后，重跑修复前必崩的题
# （crack-7z-hash/extract-elf/fix-git 三题 install 早于 445a80a 修复，全死于 KeyError）
set -u
HARBOR=~/lrn/tb_venv/bin/harbor
export PYTHONPATH=~/lrn/ai
TASKS=~/lrn/tb21/tasks
LOG=/tmp/tb_night2.log
: > $LOG

# 阻塞跟随主批：进程消失才继续（夜班值守模式）
while pgrep -f 'tb_night.sh' >/dev/null; do sleep 60; done
echo "=== [$(date '+%m-%d %H:%M:%S')] 主批结束，补跑开始 ===" >> $LOG

for t in crack-7z-hash extract-elf fix-git; do
  echo "=== [$(date '+%m-%d %H:%M:%S')] RERUN $t ===" >> $LOG
  timeout 5400 $HARBOR run -p $TASKS/$t --agent tb_bonsai:BonsaiTB \
    --agent-timeout-multiplier 3 >> $LOG 2>&1
  echo "=== [$(date '+%m-%d %H:%M:%S')] EXIT=$? $t ===" >> $LOG
  docker ps -aq --filter "name=${t}__" | xargs -r docker rm -f >/dev/null 2>&1
done
echo "NIGHT2_DONE $(date '+%m-%d %H:%M:%S')" >> $LOG
