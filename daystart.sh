#!/usr/bin/env bash
# 白天自动战场总入口（cron 5:30）：起靶场 → autoshot 轮打（闸关全火力）
# 手动: ./daystart.sh noshot   # 只起靶场不发射（调试用）
set -u
cd "$(dirname "$0")" || exit 1
RUNDIR=run; mkdir -p "$RUNDIR"
PY="$(pwd)/venv/bin/python"; [ -x "$PY" ] || PY=python3

echo "== daystart $(date '+%F %T') =="

# ---- 1. 自建/本地靶场拉起（已活跳过）----
up() {  # up <url> <起命令...>
  local url="$1"; shift
  curl -s -o /dev/null -m 3 "$url/" && { echo "[ok] 已在线: $url"; return 0; }
  nohup "$@" >/dev/null 2>&1 &
  sleep 3
  curl -s -o /dev/null -m 3 "$url/" && echo "[start] 已拉起: $url" || echo "[warn] 拉起失败: $url"
}
( cd elite_range && nohup "$PY" app.py > "$OLDPWD/$RUNDIR/range_18100.log" 2>&1 & ) 2>/dev/null
curl -s -o /dev/null -m 3 http://127.0.0.1:18100/ && echo "[ok] 靶场 18100 在线" || echo "[start] 靶场 18100 拉起中"
( cd hard_range && nohup "$PY" app.py > "$OLDPWD/$RUNDIR/range_18097.log" 2>&1 & ) 2>/dev/null
curl -s -o /dev/null -m 3 http://127.0.0.1:18097/ && echo "[ok] 靶场 18097 在线" || echo "[start] 靶场 18097 拉起中"
up http://127.0.0.1:18080 "$PY" dsvw.py --port=18080

# pyGoat Django 靶 18090（0927 入轮）：已活跳过，死了才拉（Django 起得慢，宽限 5s）
if ! curl -s -o /dev/null -m 3 http://127.0.0.1:18090/; then
  ( cd pyGoat && nohup ../pygoat_venv/bin/python manage.py runserver 127.0.0.1:18090 --noreload > "$OLDPWD/$RUNDIR/pygoat_18090.log" 2>&1 & ) 2>/dev/null
  sleep 5
  curl -s -o /dev/null -m 3 http://127.0.0.1:18090/ && echo "[start] pyGoat 18090 已拉起" || echo "[warn] pyGoat 18090 拉起失败"
else
  echo "[ok] pyGoat 18090 在线"
fi

# ---- 2. vulhub docker 靶（镜像已在本地才起，绝不自动 pull 大镜像）----
VH="$(pwd)/rag_src/vulhub"
declare -A VHMAP=([8983]=log4j/CVE-2021-44228 [8090]=fastjson/1.2.24-rce [7001]=weblogic/weak_password)
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  for port in 8983 8090 7001; do
    curl -s -o /dev/null -m 3 "http://127.0.0.1:$port/" && { echo "[ok] vulhub $port 在线"; continue; }
    d="$VH/${VHMAP[$port]}"
    [ -f "$d/docker-compose.yml" ] || { echo "[warn] $port 无 compose: $d"; continue; }
    # 镜像已在本地才 up（compose 文件里的 image 名本地存在）
    imgs=$(grep -hoE 'image:[[:space:]]*\S+' "$d/docker-compose.yml" | awk '{print $2}')
    have=1
    for im in $imgs; do docker images --format '{{.Repository}}:{{.Tag}}' | grep -qxF "$im" || have=0; done
    [ "$have" = "1" ] && { ( cd "$d" && docker compose up -d >/dev/null 2>&1 ) && echo "[start] vulhub $port compose up" || echo "[warn] vulhub $port up 失败"; }
    [ "$have" = "0" ] && echo "[skip] vulhub $port 镜像不在本地，跳过（不自动 pull）"
  done
else
  echo "[skip] docker 不可用，vulhub 3 靶跳过"
fi

# ---- 3. 已有战场在跑 → 今日不自动（尊重在场战场，不杀）----
if pgrep -f '[a]ttack\.py' >/dev/null 2>&1; then
  echo "== 检测到已有战场在跑，今日自动轮打跳过（18:40 dayend 照常）=="
  exit 0
fi

# ---- 4. 发射（noshot=只起靶场）----
if [ "${1:-}" = "noshot" ]; then
  echo "== noshot 模式：靶场已就绪，不发射 =="
  exit 0
fi
# dayloop 循环：打完一轮自动再发直到 dayend 收兵（0923 修单轮即停空档）
nohup ./dayloop.sh >/dev/null 2>&1 &
echo "== dayloop 已发射（打完自动再发，18:40 dayend 收兵）=="
