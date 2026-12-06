#!/bin/bash
# 跨场任务编排发射器（补丁 54 / 计划.txt #13）：扫 run/deferred.json 到期未发射任务，
# 带 note 作 DIRECTIVE 自动重开战场收割（今天埋马 N 小时后收割类长链）。
# cron 每小时跑一次；与 attack.py 开局注入互斥（谁先标 fired=1 谁执行，防双重发射）。
set -u
cd "$(dirname "$0")" || exit 1
J="run/deferred.json"
[ -f "$J" ] || exit 0
command -v jq >/dev/null 2>&1 || { echo "jq 缺失"; exit 0; }
now=$(date +%s)
id=$(jq -r --argjson n "$now" '[.[] | select((.fired//0)==0 and .due<=$n)] | sort_by(.due) | .[0].id // empty' "$J" 2>/dev/null)
{ [ -z "$id" ] || [ "$id" = "null" ]; } && exit 0  # 0922r20 P3-1：显式括号定界——后续维护加一个 && 不会静默改义
# 有战场在跑：不抢 slot（run.sh 互斥锁也会拒发），下小时 cron 再试
if pgrep -f '[a]ttack\.py' >/dev/null 2>&1; then
  echo "$(date '+%F %T') 战场占用，跳过本轮"; exit 0
fi
row=$(jq -r --argjson i "$id" '.[] | select(.id==$i)' "$J")
tgt=$(jq -r '.target'      <<<"$row")
note=$(jq -r '.note'       <<<"$row")
name=$(jq -r '.name'       <<<"$row")
eng=$(jq -r '.engine // "bigbang"' <<<"$row")
echo "$(date '+%F %T') 发射 #$id「$name」→ $tgt (engine=$eng)"
# 先标 fired 防重复发射（发射失败想重试：jq 改回 fired=0 即可）
jq --argjson i "$id" --argjson t "$now" \
   '(.[] | select(.id==$i) | .fired)=1 | (.[] | select(.id==$i) | .fired_at)=$t' "$J" > "$J.tmp" && mv "$J.tmp" "$J"
# 一次一场（多到期任务按 due 先后逐小时放）：timeout/预算 run.sh 内控
ENGINE="$eng" DIRECTIVE="[auto harvest #$id $name] $note" nohup ./run.sh "$tgt" > "run/defer_$id.log" 2>&1 &
_pid=$!
# 0921 交叉检查 P1-6：发射后 90s 存活探测——run.sh 自检失败（靶不通/引擎 503）会在 90s 内退出，
# 原来标了 fired=1 任务即永久丢失；现回滚 fired=0 由下小时 cron 重试（tries 封顶 3 防死循环）
sleep 90
if ! kill -0 $_pid 2>/dev/null; then
  _tries=$(jq -r --argjson i "$id" '.[] | select(.id==$i) | .tries // 0' "$J")
  if [ "${_tries:-0}" -lt 3 ]; then
    jq --argjson i "$id" --argjson tr "$((_tries + 1))" \
       '(.[] | select(.id==$i)) |= (.fired=0 | .tries=$tr)' "$J" > "$J.tmp" && mv "$J.tmp" "$J"
    echo "$(date '+%F %T') !! run.sh 90s 内退出（自检失败？），已回滚 fired=0 待重试（tries=$((_tries + 1))/3），log: run/defer_$id.log"
  else
    echo "$(date '+%F %T') !! 重试 3 次仍失败，弃单 #$id（log: run/defer_$id.log）"
  fi
else
  echo "$(date '+%F %T') 发射存活（自检通过/侦察中），战报: run/ 最新 log"
fi
