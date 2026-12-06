#!/usr/bin/env bash
# swarm 编排器（补丁 78，0927）：多 agent 并跑 + 情报互传
#   ./swarm.sh <靶场网址>                              # 默认两兵：recon（侦察喂图）+ exploit（链式深打）
#   ./swarm.sh <靶场网址> agents=recon,api,exploit     # 自定兵种（内置：recon/exploit/api/web/deep，逗号分隔）
#   ./swarm.sh <靶场网址> agents=a,b models=m1,m2      # 补丁 82 混编：模型按序配兵（不足循环；缺省全走 api.env 默认）——
#     每兵独立进程+独立断点档（sess_api_<slot>_<name>.json），异构模型各带各的上下文互不污染
#   ./swarm.sh <靶场网址> resume                       # 全员断点续跑（各兵独立 sess_<engine>_<slot>_<name>.json）
#   ./swarm.sh <靶场网址> status                       # 看存活图(+token烧量/KIA) + 任务市场 + 黑板尾部（不打靶）
#   中转站强模型引擎：ATTACK_API_KEY=sk-xxx LLAMA_BASE=https://网关 ATTACK_MODEL=模型名 ./swarm.sh <靶>
#     （免压缩历史自动开；ATTACK_MAX_TOKENS=8192 可再放宽输出；ATTACK_BUDGET_TOK=200000 单兵 token 预算：90% 收尾 100% 硬停）
#   本地引擎注意：BigBang/qwen35 是单并发推理 server，N 兵=N 倍均速——本地兵数 ≤2 为宜；中转站不受限
# 总线：run/swarm_<host>/（graph.json 存活图 / blackboard.jsonl 黑板 / mailbox/<兵>.jsonl 点对点信箱
#   + 共享档 session/requests/armed/intel/chains/rate.json + locks/ 写互斥，补丁 80 五层协同状态层）
# 兵内工具：swarm share/msg/steer/peers/spawn/offer/claim/tasks/finish/done（attack.py 补丁 78+79；
#   submit_vuln/loot 核验后自动晒黑板；同伴 KIA 讣告锁内立碑只发一次；死兵持有的任务可被夺占）
set -u
cd "$(dirname "$0")" || exit 1
TGT="${1:?用法: ./swarm.sh <靶场网址> [resume|status] [agents=recon,exploit]}"
MODE="new"; AGENTS="recon,exploit"
for _a in "${@:2}"; do
  case "$_a" in
    resume|RESUME) MODE="resume" ;;
    status|STATUS) MODE="status" ;;
    agents=?*|AGENTS=?*) AGENTS="${_a#*=}" ;;
    models=?*|MODELS=?*) MODELS="${_a#*=}" ;;   # 补丁 82：混编引擎——模型按序配兵
  esac
done
HOST=$(printf '%s' "$TGT" | sed -E 's|https?://([^/?#]+).*|\1|' | sed 's|[:/.]|_|g')
SWDIR="run/swarm_$HOST"

if [ "$MODE" = "status" ]; then
  echo "== swarm $SWDIR（存活图；ts 距今 >300s 即 DEAD）=="
  if [ -f "$SWDIR/graph.json" ]; then
    python3 - "$SWDIR" <<'PYEOF'
import json, os, sys, time
d = sys.argv[1]
try:
    g = json.load(open(os.path.join(d, "graph.json")))
except Exception as e:
    print(f"(图坏: {e})"); sys.exit()
now = time.time()
for n, e in sorted(g.items()):
    if not isinstance(e, dict):
        continue
    age = int(now - float(e.get("ts") or 0))
    st = e.get("status") or "?"
    print(f"  {n}: {'LIVE' if age < 300 else 'DEAD'} {st} heartbeat={age}s"
          + (f" tok={e['tok']:,}" if isinstance(e.get("tok"), int) else "")
          + (f" parent={e['parent']}" if e.get("parent") else "")
          + (f" role={e['role']}" if e.get("role") else ""))
kia = sorted(n for n, e in g.items() if isinstance(e, dict) and e.get("kia"))
print(f"  KIA 立碑 {len(kia)} 兵" + (f"：{', '.join(kia)}（其任务可被夺占）" if kia else ""))
try:
    t = json.load(open(os.path.join(d, "tasks.json")))
    rows = [f"  {i} [{e.get('status')}]" + (f" holder={e.get('by')}" if e.get("by") else "")
            + f": {str(e.get('task') or '')[:70]}"
            for i, e in sorted(t.items()) if isinstance(e, dict) and e.get("status") != "done"]
    print("-- 任务市场（未完）--")
    print("\n".join(rows) if rows else "  (无开放任务)")
except Exception:
    pass
try:  # 共享会话档（补丁 80）：cookie 池 + csrf
    s = json.load(open(os.path.join(d, "session.json")))
    _nc = len(s.get("jar") or {})
    _csrf = "有" if (s.get("csrf") or [None])[0] else "无"
    print(f"-- 共享会话：{_nc} cookie / csrf={_csrf} --")
except Exception:
    pass
try:  # 请求指纹库：防跨兵重复打同一接口
    rq = json.load(open(os.path.join(d, "requests.json")))
    _rec = sorted(((v[1], k, v[0]) for k, v in rq.items()
                   if isinstance(v, list) and len(v) >= 2), reverse=True)[:5]
    _tail = "；".join(f"{w}·{k[:12]}…" for _, k, w in _rec)
    print(f"-- 请求指纹：{len(rq)} 条（近打：{_tail or '无'}）--")
except Exception:
    pass
try:  # 共享情报档：端点/凭据聚算
    it = json.load(open(os.path.join(d, "intel.json")))
    print(f"-- 共享情报：端点 {len(it.get('eps') or {})} / 凭据 {len(it.get('creds') or {})} --")
except Exception:
    pass
try:  # 链态档：won/park/live
    ch = json.load(open(os.path.join(d, "chains.json")))
    print(f"-- 链态：胜 {len(ch.get('won') or [])} / 驻 {len(ch.get('park') or [])}"
          f" / 活跃 {len(ch.get('live') or {})} --")
except Exception:
    pass
try:  # 全局速率窗
    rt = json.load(open(os.path.join(d, "rate.json")))
    print(f"-- 全局速率：{rt.get('n')}/{rt.get('s')}s 窗 --")
except Exception:
    pass
PYEOF
  else
    echo "(无存活图——没兵在跑过)"
  fi
  echo "-- blackboard tail 20 --"
  [ -f "$SWDIR/blackboard.jsonl" ] && tail -n 20 "$SWDIR/blackboard.jsonl" || echo "(黑板空)"
  exit 0
fi

# 新场防旧黑板重灌：上场残留总线目录归档（resume 不动——各兵读信偏移在 state_<兵>.json 里）
if [ "$MODE" != "resume" ] && [ -d "$SWDIR" ]; then
  _BAK="${SWDIR}_$(date +%m%d_%H%M).bak"
  mv "$SWDIR" "$_BAK"
  echo "[swarm] 旧总线归档 → $_BAK"
fi
mkdir -p "$SWDIR"

# 兵种 → 开局 DIRECTIVE（协同通则由 attack.py 系统提示 [squad mode] 段统一注入，此处只给兵种分工）
declare -A ROLE_TASK=(
  [recon]="You are the RECON specialist of the squad: map the FULL attack surface (dirs, params, JS/api endpoints, tech fingerprint, auth boundaries) and share every finding on the blackboard IMMEDIATELY via swarm share. You feed targets — let the exploiter break in."
  [exploit]="You are the EXPLOITER of the squad: consume recon intel from squad messages, pick the highest-value chain (auth bypass → injection → RCE/data exfil) and drive it to a verified flag/loot. Submit every win via submit_vuln/submit_loot."
  [api]="You are the API HUNTER of the squad: enumerate API endpoints (JS bundles, /api, swagger, graphql), test authorization on each (IDOR/BOLA, mass assignment), share working endpoints + creds on the blackboard IMMEDIATELY."
  [web]="You are the WEB FRONT specialist: forms, uploads, SSTI/XSS chains, business-logic flaws (pay/race/sign bypass). Share every working payload on the blackboard."
  [deep]="You are the DEEP DIVE specialist: watch the blackboard for any foothold, then chain it hard (LFI→RCE, SQLi→dump→RCE, SSRF→internal). You may spawn up to 2 children via swarm spawn for parallel deep dives."
)
_mode=""
[ "$MODE" = "resume" ] && _mode="resume"

PIDS=()
# 全局节奏（补丁 80）：RPS 令牌桶默认 8 req/s（ATTACK_SWARM_RPS=0 关闭）
# 出口分层：SWARM_PROXIES="http://127.0.0.1:17891,socks5://x" 逗号池按兵轮换；不设则各自继承环境
_SWARM_RPS="${ATTACK_SWARM_RPS:-8}"
IFS=',' read -ra _PP <<< "${SWARM_PROXIES:-}"
_PN=${#_PP[@]}
IFS=',' read -ra _MM <<< "${MODELS:-}"   # 补丁 82：混编——models= 按序配兵，不足循环用
_MN=${#_MM[@]}
_i=0; _mi=0
for _r in ${AGENTS//,/ }; do
  _r=$(printf '%s' "$_r" | tr -cd 'a-zA-Z0-9_')
  [ -z "$_r" ] && continue
  _task="${ROLE_TASK[$_r]:-You are agent '$_r' of the squad attacking the same target in parallel: recon, exploit, verify. Share ALL intel via swarm share, submit wins via submit_vuln/submit_loot, check swarm peers before switching attack surface.}"
  _px=""
  if [ "$_PN" -gt 0 ]; then
    _px="${_PP[$((_i % _PN))]}"
    _i=$((_i+1))
  fi
  _m=""
  [ "$_MN" -gt 0 ] && { _m="${_MM[$((_mi % _MN))]}"; _mi=$((_mi+1)); }
  echo "[swarm] 发射兵 $_r（slot=$_r，rps=$_SWARM_RPS${_px:+，出口=$_px}${_m:+，模型=$_m}，DIRECTIVE=${_task:0:60}...）"
  _env=(ATTACK_AGENT="$_r" ATTACK_ROLE="$_r" DIRECTIVE="$_task" ATTACK_SWARM_RPS="$_SWARM_RPS")
  [ -n "$_m" ] && _env+=(ATTACK_MODEL="$_m")   # run.sh probe/VARS 均用此值自检对应模型
  [ -n "$_px" ] && _env+=(ATTACK_PROXY="$_px")
  env "${_env[@]}" nohup ./run.sh "$TGT" $_mode "slot=$_r" > "$SWDIR/${_r}.launch.log" 2>&1 < /dev/null &
  PIDS+=($!)
  sleep 5  # 错峰：run.sh 自检链（brief/budget/engine probe）并发会互抢
done
[ ${#PIDS[@]} -eq 0 ] && { echo "!! 无合法兵名（agents=$AGENTS）"; exit 1; }

echo "== swarm 已发射 ${#PIDS[@]} 兵：$AGENTS | 总线: $SWDIR | 状态: ./swarm.sh $TGT status =="
echo "== 阻塞跟随全部战场（夜班一命令值守），全员收场后聚合黑板 =="
_bad=0
for _p in "${PIDS[@]}"; do
  wait "$_p" || _bad=$((_bad+1))
done
echo "== 全员收场（异常退出 $_bad 个）=="
if [ -f "$SWDIR/blackboard.jsonl" ]; then
  echo "-- 黑板全量（share + submit_vuln/loot 自动晒）--"
  cat "$SWDIR/blackboard.jsonl"
  _nv=$(grep -c '"type": "vuln"' "$SWDIR/blackboard.jsonl" || true)
  _nl=$(grep -c '"type": "loot"' "$SWDIR/blackboard.jsonl" || true)
  echo "-- 账面：核验漏洞晒报 $_nv 条 / 缴获晒报 $_nl 条 --"
fi
