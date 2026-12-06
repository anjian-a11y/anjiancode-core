#!/usr/bin/env bash
# batchfire.sh —— vulhub 全库单兵循环靶场（2026-09-29）
# 分批起靶(端口改写 18101+ 防冲突) → autoshot 单流逐靶轮打 → down → 下一批；4 批一轮无限循环
# 用法: ./batchfire.sh           # 无限循环（默认）
#       ./batchfire.sh 2         # 只打第 2 批一轮
# 断点铁律沿用 autoshot：sess 在且新鲜自动 resume，靶下线自检跳过
set -u
cd "$(dirname "$0")"
# 0930：vulhub 靶不植旗（18120 Webmin 全盘扫描实证：无任何 flag{}/key{} 旗文本）——旗模式追幻影旗，
# 要么 Perl/CSS 源码误报旗入账假"全部拿下"（key{$k->{'name'}} 实证），要么轮次耗尽白死；
# 漏洞模式下 旗或submit_vuln实证 都算战果：CVE 复现入账 → vulns=[] 非空 → harvest 才有卡可蒸（整链闭环）
export VULNS="${VULNS:-2}"
VH=rag_src/vulhub
TMP=/tmp/vhrange
mkdir -p "$TMP"

# 批表：host端口|compose相对路径|靶名   （重 Java 靶匀开各批，同系镜像不同批）
B1="18101|weblogic/weak_password|weblogic-weakpw
18102|struts2/s2-061|s2-061
18103|thinkphp/5-rce|thinkphp5-rce
18104|joomla/CVE-2023-23752|joomla-cve2023
18105|fastjson/1.2.24-rce|fastjson-1224
18106|grafana/CVE-2024-9264|grafana-cve2024
18107|activemq/CVE-2015-5254|activemq-5254"

B2="18108|confluence/CVE-2022-26134|confluence-26134
18109|struts2/s2-045|s2-045
18110|php/8.1-backdoor|php81-backdoor
18111|drupal/CVE-2018-7600|drupal-7600
18112|solr/CVE-2017-12629-XXE|solr-xxe
18113|metabase/CVE-2021-41277|metabase-41277
18114|jupyter/notebook-rce|jupyter-rce"

B3="18115|confluence/CVE-2021-26084|confluence-26084
18116|struts2/s2-059|s2-059
18117|thinkphp/5.0.23-rce|thinkphp5023
18118|shiro/CVE-2016-4437|shiro-124
18119|log4j/CVE-2021-44228|log4j2-44228
18120|webmin/CVE-2019-15107|webmin-15107"

B4="18121|spring/CVE-2022-22947|springgateway-22947
18122|struts2/s2-032|s2-032
18123|struts2/s2-057|s2-057
18124|tomcat/CVE-2020-1938|tomcat-ghostcat
18125|jackson/CVE-2017-7525|jackson-7525
18126|nginx/CVE-2017-7529|nginx-7529"

log() { echo "[$(date +%H:%M:%S)] $*"; }

# gen_compose <compose.yml> <host端口> <靶名> —— yaml 级改写全部宿主端口（首个数字端口映射为靶端口，其余剔除）
gen_compose() {
  python3 - "$1" "$2" "$3" <<'PY'
import sys, yaml, copy
src, port, name = sys.argv[1], int(sys.argv[2]), sys.argv[3]
d = yaml.safe_load(open(src))
first = True
for svc in (d.get('services') or {}).values():
    ps = svc.get('ports') or []
    out = []
    for p in ps:
        # 归一 "8080:80" / "1.2.3.4:8080:80" 长串
        parts = str(p).split(':')
        if first and len(parts) >= 2:
            out.append(f"{port}:{parts[-1]}")   # 首个映射对外，其余容器内部服务不暴露
            first = False
    svc['ports'] = out
open(f"/tmp/vhrange/{name}.yml", 'w').write(yaml.safe_dump(d, sort_keys=False))
PY
}

up_batch() {  # 起一整批，返回就绪靶 URL 列表（stdout）
  local batch="$1" ready=""
  while IFS='|' read -r port cpath name; do
    [ -z "$name" ] && continue
    local src="$VH/$cpath/docker-compose.yml"
    [ -f "$src" ] || { log "!! 无 compose: $cpath"; continue; }
    gen_compose "$src" "$port" "$name" || { log "!! 改写失败: $name"; continue; }
    docker compose -f "$TMP/$name.yml" -p "vhr_$name" up -d --quiet-pull 2>/dev/null \
      && ready+="$port $name"$'\n' || log "!! 起靶失败: $name"
  done <<< "$batch"
  printf '%s' "$ready"
}

down_batch() {  # 参数：up 返回的 ready 行
  while read -r port name; do
    [ -z "$name" ] && continue
    docker compose -f "$TMP/$name.yml" -p "vhr_$name" down -v --remove-orphans >/dev/null 2>&1
    log "  down: $name"
  done <<< "$1"
}

fire_batch() {
  local bid="$1"
  local batch_var="B$bid"
  local batch="${!batch_var}"
  log "== 批 $bid 起靶 =="
  local ready; ready=$(up_batch "$batch")
  local n=$(grep -c . <<< "$ready" || true)
  log "批 $bid 就绪 $n 靶，等 40s 服务预热"
  sleep 40
  local list="run/vh_batch_${bid}.txt"; : > "$list"
  while read -r port name; do
    curl -s -m 5 -o /dev/null "http://127.0.0.1:$port" && echo "http://127.0.0.1:$port  # $name" >> "$list"
  done <<< "$ready"
  log "批 $bid 清单：$(wc -l < "$list") 靶 → autoshot 开打"
  ./autoshot.sh "$list"
  down_batch "$ready"
  log "== 批 $bid 收场 =="
}

if [ $# -ge 1 ]; then
  fire_batch "$1"
  exit 0
fi
while :; do
  for b in 1 2 3 4; do fire_batch "$b"; done
  log "=== 一轮 4 批打完，歇 5 分钟再循环（断点 resume，打穿的靶 budget 降档）==="
  sleep 300
done
