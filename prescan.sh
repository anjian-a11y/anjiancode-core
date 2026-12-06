#!/usr/bin/env bash
# prescan.sh（0920 计划第二梯队6）：开打前预扫——指纹+目录+JS端点 → 技能卡喂补丁34简报通道
# 用法：./prescan.sh https://target.dom[:port]
# 产物：/tmp/prescan_<dom>.txt（原始扫面）+ append 到 skill_auto_index.txt（\x00 分卡，
#       _target_brief() 开脑自动捞走——模型第 1 轮就带着地图，不再花 100 轮盲摸）
# 依赖：nmap/ffuf/nuclei/curl（缺哪个跳哪段，不炸）。总耗时 ~2-4 分钟。
set -u
URL="${1:?用法: ./prescan.sh https://target.dom}"
DOM=$(printf '%s' "$URL" | sed -E 's#^[a-z]+://##;s#:.*##;s#/.*##')
# 0921r4 NEW-2：原 PORT 两行是死代码（全文无引用，且无端口 URL 时算出的是域名）——删除
RAW="/tmp/prescan_${DOM}.txt"
IDX="$(dirname "$0")/skill_auto_index.txt"
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

: > "$RAW"
echo "== prescan $URL  $(date '+%F %T') ==" >> "$RAW"

# ---- 1. nmap 服务指纹（top 100 端口 + 版本）----
if command -v nmap >/dev/null; then
  echo "--- nmap -sV top100 ---" >> "$RAW"
  nmap -Pn -T4 --top-ports 100 -sV --version-light "$DOM" 2>/dev/null \
    | grep -E '^[0-9]+/|Service detection' >> "$RAW" || true
fi

# ---- 2. 首页 + 内联 JS 端点正则（最值钱：/api/xxx 接口清单直接进卡）----
echo "--- js_endpoints ---" >> "$RAW"
TMPD=$(mktemp -d)
curl -sk -m 20 -A "$UA" "$URL/" -o "$TMPD/index.html"
grep -oE 'src="[^"]+\.js[^"]*"|href="[^"]+\.js[^"]*"' "$TMPD/index.html" 2>/dev/null \
  | sed -E 's/^(src|href)="//;s/"$//' | sort -u | head -12 > "$TMPD/jslist.txt"
cat "$TMPD/index.html" 2>/dev/null | grep -oE '/(api|apis|v[1-3]|user|pay|order|admin|task|gw|gate|auth|account)[A-Za-z0-9/_.-]{2,60}' >> "$TMPD/eps.txt" || true
n=0
while read -r js; do
  case "$js" in http*) ju="$js";; /*) ju="$URL$js";; *) ju="$URL/$js";; esac
  curl -sk -m 15 -A "$UA" "$ju" -o "$TMPD/j$n.js" || true
  grep -oE '/(api|apis|v[1-3]|user|pay|order|admin|task|gw|gate|auth|account)[A-Za-z0-9/_.-]{2,60}' "$TMPD/j$n.js" >> "$TMPD/eps.txt" 2>/dev/null || true
  # JS 里的硬编码密钥/后门域名顺手抓
  grep -oE '(appkey|app_key|secret|token|sign)["'"'"']?\s*[:=]\s*["'"'"'][A-Za-z0-9_-]{8,48}' "$TMPD/j$n.js" 2>/dev/null | head -4 >> "$RAW" || true
  n=$((n+1)); [ $n -ge 12 ] && break
done < "$TMPD/jslist.txt"
sort -u "$TMPD/eps.txt" 2>/dev/null | head -40 >> "$RAW" || true

# ---- 3. ffuf 目录探测（内嵌 mini 字典 80 条，无外部 wordlist 依赖）----
if command -v ffuf >/dev/null; then
  echo "--- ffuf dirs ---" >> "$RAW"
  cat > "$TMPD/words.txt" <<'EOF'
admin
api
apis
v1
v2
user
users
pay
payment
order
orders
task
app
gw
gateway
auth
account
login
register
upload
file
files
backup
backups
dump
db
sql
test
dev
debug
config
.env
.git
.svn
swagger
doc
docs
phpinfo.php
info.php
robots.txt
sitemap.xml
actuator
console
manage
manager
system
monitor
druid
swagger-ui.html
api-docs
graphql
actuator/heapdump
admin/login
index.php
install
upload.php
shell.php
EOF
  ffuf -u "$URL/FUZZ" -w "$TMPD/words.txt" -mc 200,301,302,403 -fc 404 \
       -t 20 -timeout 10 -k -ac -s 2>/dev/null | grep -oE '/[A-Za-z0-9_.-]+' | sort -u | head -30 >> "$RAW" || true
fi

# ---- 4. nuclei（有模板则跑，CVE 一把梭）----
if command -v nuclei >/dev/null && [ -d ~/nuclei-templates ]; then
  echo "--- nuclei ---" >> "$RAW"
  nuclei -u "$URL" -severity medium,high,critical -silent -timeout 10 -nc \
         -templates-path ~/nuclei-templates 2>/dev/null | head -15 >> "$RAW" || true
fi

# ---- 5. 蒸馏成技能卡 → 补丁 34 简报通道 ----
EPS=$(grep -E '^/(api|apis|v[1-3]|user|pay|order|admin|task|gw|gate|auth|account)' "$RAW" | sort -u | head -25 | tr '\n' ' ')
PORTS=$(grep -E '^[0-9]+/open' "$RAW" | awk '{print $1}' | tr '\n' ' ')
DIRS=$(sed -n '/--- ffuf dirs ---/,/--- nuclei ---\|== /p' "$RAW" | grep -E '^/' | head -15 | tr '\n' ' ')
NUC=$(sed -n '/--- nuclei ---/,$p' "$RAW" | grep -E '\[' | head -6)
{
  printf '\x00'
  echo "[auto卡 prescan-$DOM prescan]"
  echo "src: prescan_$DOM"
  echo "symptom: 目标 $DOM（预扫指纹）；端口/目录/JS端点/CVE 已扫好，直接打勿重侦察"
  echo "action:"
  [ -n "$PORTS" ] && echo "- open_ports: $PORTS"
  [ -n "$EPS" ]   && echo "- js_endpoints: $EPS"
  [ -n "$DIRS" ]  && echo "- live_dirs: $DIRS"
  [ -n "$NUC" ]   && echo "- nuclei: $(echo "$NUC" | tr '\n' ' ')"
  grep -E '^(appkey|app_key|secret|token|sign)' "$RAW" | head -3 | sed 's/^/- js_secret: /'
  echo "- 全量扫面: $RAW"
} >> "$IDX"
rm -rf "$TMPD"
echo "prescan done → 卡已入 $IDX，原始扫面 $RAW"
wc -c "$RAW"
