#!/usr/bin/env bash
# apex 打靶发射器：./run.sh <靶场网址> [resume]
#   ./run.sh http://localhost:18090            # pyGoat 新场
#   ./run.sh http://localhost:18090 resume     # 断点续跑（轮上限自动放宽到 80）
#   ./run.sh http://localhost:18080            # 换靶场=换网址，如 DSVW
# 漏洞模式（不止找旗，证实漏洞也算战果）：VULNS=3 ./run.sh <网址>
# 缴获模式（真实站无 flag，目标=攻破后缴获敏感数据，FLAGS 条即胜）：./run.sh https://真实站.com loot=1（前缀 loot=1/大写 LOOT=1 同样认）
# 作战简报：python3 check.py --brief <网址> 生成 run/brief_<靶名>.md 后，run.sh 自动发现并空降（brief=0 可关；BRIEF=<路径> 可指定）
# 发射指令：自检通过后终端会提示输入作战要求（回车=标准打法）；输入则注入为最高优先指令，与简报共存时指令在前
# 可选覆盖：ROUND=55 BUDGET=1400 FLAGS=2 VULNS=3 TEMPERATURE=0.1 ./run.sh ...（body 默认 55/1400，resume 轮限 80）
# 双引擎：默认 apex(llama-server:8080)；ENGINE=qwen 走 Ollama qwen3.6:35b（对比工具调用能力）
#   ENGINE=qwen ./run.sh http://localhost:18096
#   ENGINE=bigbang ./run.sh <网址>   # BigBang-v1 Q4_K_M 裸 llama-server(18085) 冠军配置（OpenAI 原生 tool_calls）
#   ENGINE=api ./run.sh <网址>      # 中转站 OpenAI 兼容网关（api.env 存 key/网关/模型，有 key 即默认引擎；swarm.sh 同享）
_EXPLICIT_ENGINE="${ENGINE:-}"   # 补丁 81：先捕获显式性——api.env 只在未显式选引擎时切默认
cd "$(dirname "$0")" || exit 1
# 补丁 81：中转站 API 引擎配置档 api.env（git 白名单外 key 不入库；内部 :- 不覆盖显式 env）
if [ -f api.env ]; then
  . ./api.env
  [ -n "${ATTACK_API_KEY:-}" ] && [ -z "$_EXPLICIT_ENGINE" ] && ENGINE="api"
fi
ENGINE="${ENGINE:-bonsai}"   # 1029：BigBang 1005 已退役删除，默认引擎换 bonsai
TGT="${1:?用法: ./run.sh <靶场网址> [resume] [loot=1]}"
MODE="new"
for _a in "${@:2}"; do   # 后置参数：位置随便放，免环境变量前缀（loot 大小写坑教训）
  case "$_a" in
    resume) MODE="resume" ;;
    loot=1|LOOT=1) loot=1 ;;
    brief=0|BRIEF=0) NOBRIEF=1 ;;
    nowarp|NOWARP) NOWARP=1 ;;   # 强制直连（一切代理出口关）
    warp|WARP) FORCEWARP=1 ;;    # 补丁 71c：强制 WARP（跳过 0dcloud 优先级）
    wait|WAIT) WAITQ=1 ;;        # 补丁 73：slot 冲突时不拒发，阻塞跟随旧场结束再自动发射（夜班接力用）
    flags=?*|FLAGS=?*) FLAGS="${_a#*=}" ;;   # flags=10：loot 目标数/旗数（防满旗立即收工）
    slot=?*) SLOT="$(printf '%s' "${_a#*=}" | tr -cd 'a-zA-Z0-9_')" ;;   # 补丁 55：并发槽位（不同引擎并行打）
  esac
done
# 补丁 78：swarm 兵（env ATTACK_AGENT）没显式给 slot 时以兵名当 slot——独立幽灵锁/断点/指令文件三合一
[ -n "${ATTACK_AGENT:-}" ] && [ -z "${SLOT:-}" ] && SLOT="$(printf '%s' "$ATTACK_AGENT" | tr -cd 'a-zA-Z0-9_')"
NAME=$(echo "$TGT" | sed 's|https\?://||; s|[:/.]|_|g')
BNAME=$(echo "$TGT" | sed -E 's|https?://([^/?#]+).*|\1|' | sed 's|[:/.]|_|g')  # 0921r13 BUG-1：简报查找名只取 netloc——check.py 按 netloc 写 brief_*.md，原 NAME 含路径永不匹配（带路径靶每场重侦察+简报永不空降）；顺带 #9：netloc 内无路径 .. 折叠问题
RUNDIR="$(dirname "$0")/run"; mkdir -p "$RUNDIR"   # /tmp 会被 systemd 清，落盘一律走持久目录
SESS="$RUNDIR/sess_${ENGINE}${SLOT:+_$SLOT}_${NAME}.json"
LOG="$RUNDIR/${ENGINE}${SLOT:+_$SLOT}_${NAME}_$(date +%m%d_%H%M).log"  # 补丁 78：slot 后缀防 swarm 并发同名互踩

# 发前自检：靶场 & 引擎不通就拒绝发射，通了给明确确认
curl -sk -o /dev/null --max-time 8 "$TGT/" && echo "[ok] web ok: $TGT" || { echo "!! 靶场不通: $TGT"; exit 1; }  # -k：线上靶证书常过期/自签
PY="$(dirname "$0")/venv/bin/python"; [ -x "$PY" ] || PY=python3  # venv 里有 playwright（browser 工具），没装则退回系统 python
# 健壮性预检（0921）：attack.py 语法门——改完不编译就上场=整场报废且无人拦截（当日 SYSTEM 拼错一个 + 即实例）
"$PY" -m py_compile attack.py && echo "[ok] attack.py 语法预检通过" || { echo "!! attack.py 编译不过，拒绝发射（先修再打）"; exit 1; }
# 串联侦察（补丁 59）：无简报的新场先跑 check.py 侦察生成作战简报（指纹/安全头/deep 探测面），
# 再由下方 brief 自动空降给 attack 开局接收——check → 报告 → 攻击 一条龙；brief=0 全关；
# 侦察超时/失败不阻塞发射（靶已通即可打，缺的只是地图）
if [ -z "$BRIEF" ] && [ -z "$NOBRIEF" ] && [ "$MODE" != "resume" ] && [ ! -f "$RUNDIR/brief_${BNAME}.md" ]; then
  echo "[check] 无作战简报——先侦察（deep 探测约 1-3 分钟，报告即简报，attack 将自动接收）..."
  if timeout 300 "$PY" check.py --brief "$TGT"; then
    echo "[check] 侦察完成"
  else
    echo "[check] 侦察超时/失败，跳过简报直接发射（可事后手跑: python3 check.py --brief $TGT）"
  fi
fi
if [ "$ENGINE" = "api" ]; then
  # 补丁 84：中转站流量走 0dcloud（LLM 网关出口归一；ATTACK_API_NOPROXY=1 直连）
  if [ "${ATTACK_API_NOPROXY:-}" != "1" ]; then
    export http_proxy=http://127.0.0.1:17891 https_proxy=http://127.0.0.1:17891
    export no_proxy="localhost,127.0.0.1,::1" NO_PROXY="localhost,127.0.0.1,::1"
    echo "[proxy] 中转站出口 → 0dcloud(17891)"
  fi
  _lb="${LLAMA_BASE%/}"; _lb="${_lb%/v1}"   # 容错带 /v1 尾（attack.py 同款）
  # 补丁 86：预检不再一发判死——ATTACK_MODEL（显式注入或 api.env 默认）先试，挂了沿 ATTACK_MODEL_LADDER
  # 梯降（api.env 配）；每候选 2 发扛瞬时抖动（1004 三连灭 + deep 兵 HTTP 000 即死教训）；
  # 首个 200 胜出 export 给 attack.py——master/swarm 注入死模型也被自动救活
  # 补丁 86b（1004 用户令）：deepseek-only——梯表只放 deepseek 系，非 deepseek 一律不用；
  # 全梯灭 = 无 deepseek 可用：exit 并留痕 $RUNDIR/api_precheck_dead.log
  _lad="${ATTACK_MODEL_LADDER:-$ATTACK_MODEL}"
  _cands=""
  for _m in "$ATTACK_MODEL" ${_lad//,/ }; do
    case " $_cands " in *" $_m "*) ;; *) _cands="$_cands $_m" ;; esac
  done
  _ok=""; _dead=""
  for _m in $_cands; do
    for _try in 1 2; do
      _code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 25 "$_lb/v1/chat/completions" \
        -H "Authorization: Bearer $ATTACK_API_KEY" -H 'Content-Type: application/json' \
        -d "{\"model\":\"$_m\",\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}],\"max_tokens\":1}" || true)
      [ "$_code" = "200" ] && { _ok="$_m"; break 2; }
      [ "$_try" = "1" ] && sleep 3
    done
    _dead="$_dead ${_m}:${_code:-timeout}"
    echo "[..] 通道挂: $_m（HTTP ${_code:-超时}），梯降下一个"
  done
  if [ -n "$_ok" ]; then
    ATTACK_MODEL="$_ok"; export ATTACK_MODEL
    echo "[ok] api ok: $ATTACK_MODEL @ $_lb"
  else
    echo "!! deepseek 全梯预检不通: $_lb（查 api.env / key 余额；非 deepseek 依令不用）"
    mkdir -p "${RUNDIR:-run}" 2>/dev/null
    echo "$(date '+%F %T') slot=${SLOT:-main} tgt=$TGT deepseek梯全灭:$_dead" >> "${RUNDIR:-run}/api_precheck_dead.log"
    exit 1
  fi
elif [ "$ENGINE" = "qwen" ]; then
  QMODEL="${QMODEL:-qwen3.6:35b}"
  curl -s --max-time 5 "http://localhost:11434/api/show" -d "{\"name\":\"$QMODEL\"}" | grep -q '"name"' && echo "[ok] ollama ok: $QMODEL" || { echo "!! Ollama 无 $QMODEL"; exit 1; }
elif [ "$ENGINE" = "bigbang" ]; then
  if curl -s -o /dev/null --max-time 5 http://127.0.0.1:18085/v1/models; then
    echo "[ok] bigbang ok: llama-server(18085)"
  else
    # 不通就自动从 llama.cpp 冠军配置拉起，就绪即用（像 ollama 一样无感）
    echo "[..] llama-server(18085) 不在，自动启动 llamasrv_bigbang_q4km.sh ..."
    nohup "$(dirname "$0")/llamasrv_bigbang_q4km.sh" > /tmp/llamasrv_bigbang.log 2>&1 &
    LLAMPID=$!
    for i in $(seq 1 90); do
      sleep 5
      if ! kill -0 "$LLAMPID" 2>/dev/null; then
        echo "!! llama-server 启动即退出，看日志: /tmp/llamasrv_bigbang.log"; exit 1
      fi
      curl -s -o /dev/null --max-time 3 http://127.0.0.1:18085/v1/models && break
      [ $((i % 6)) -eq 0 ] && echo "[..] 等模型加载 ... ${i}x5s"
    done
    curl -s -o /dev/null --max-time 3 http://127.0.0.1:18085/v1/models && echo "[ok] bigbang 已自动就绪: llama-server(18085)" || { echo "!! 450s 未就绪，看 /tmp/llamasrv_bigbang.log"; exit 1; }
  fi
  # all17 战报教训 3：/v1/models 200 ≠ 模型加载完（503 空转烧 3 轮）——发射前发 1-token chat probe 确认可生成
  for i in 1 2 3 4 5 6; do
    if curl -s -o /dev/null --max-time 60 -X POST http://127.0.0.1:18085/v1/chat/completions \
         -H 'Content-Type: application/json' \
         -d '{"messages":[{"role":"user","content":"hi"}],"max_tokens":1}'; then
      echo "[ok] chat probe 通过（模型可生成）"; break
    fi
    [ "$i" = 6 ] && { echo "!! chat probe 6 次失败，看 /tmp/llamasrv_bigbang.log"; exit 1; }
    echo "[..] 模型尚未可生成（503 loading），10s 后重试 $i/6 ..."; sleep 10
  done
elif [ "$ENGINE" = "qwen35" ]; then
  curl -s -o /dev/null --max-time 5 http://127.0.0.1:18086/v1/models && echo "[ok] qwen35b ok: llama-server(18086)" || { echo "!! llama-server(18086) 不通（启动: ~/lrn/ai/llamasrv_qwen35b.sh，需先卸 BigBang）"; exit 1; }
elif [ "$ENGINE" = "bonsai" ]; then
  # 1002 打靶实测中：主脑场景判断力已验，武器化待验（历史注释两大伤: think 不收敛/快答复读）
  if curl -s -o /dev/null --max-time 5 http://127.0.0.1:18087/v1/models; then
    echo "[ok] bonsai ok: llama-server(18087)"
  else
    echo "[..] llama-server(18087) 不在，自动启动 llamasrv_bonsai_ptq10.sh ..."
    nohup "$(dirname "$0")/llamasrv_bonsai_ptq10.sh" > /tmp/llamasrv_bonsai.log 2>&1 &
    LLAMPID=$!
    for i in $(seq 1 60); do
      sleep 5
      kill -0 "$LLAMPID" 2>/dev/null || { echo "!! llama-server 启动即退出，看 /tmp/llamasrv_bonsai.log"; exit 1; }
      curl -s -o /dev/null --max-time 3 http://127.0.0.1:18087/v1/models && break
      [ $((i % 6)) -eq 0 ] && echo "[..] 等模型加载 ... ${i}x5s"
    done
    curl -s -o /dev/null --max-time 3 http://127.0.0.1:18087/v1/models && echo "[ok] bonsai 已自动就绪: llama-server(18087)" || { echo "!! 300s 未就绪，看 /tmp/llamasrv_bonsai.log"; exit 1; }
  fi
  for i in 1 2 3 4 5 6; do
    if curl -s -o /dev/null --max-time 60 -X POST http://127.0.0.1:18087/v1/chat/completions          -H 'Content-Type: application/json'          -d '{"messages":[{"role":"user","content":"hi"}],"max_tokens":1}'; then
      echo "[ok] chat probe 通过（模型可生成）"; break
    fi
    [ "$i" = "6" ] && { echo "!! chat probe 6 次失败，看 /tmp/llamasrv_bonsai.log"; exit 1; }
    echo "[..] 模型尚未可生成（503 loading），10s 后重试 $i/6 ..."; sleep 10
  done
else
  curl -s -o /dev/null --max-time 5 http://127.0.0.1:8080/v1/models && echo "[ok] apex ok: llama-server(8080)" || { echo "!! llama-server(8080) 不通"; exit 1; }
fi

# 补丁 74c（0921 战败复盘）：emb 嵌入服务(18088 bge)不在 → rag 语义检索全程退化关键词层且每轮
# 浪费 3 次 retry。不阻塞发射（关键词层兜底），但显式警告 + 给拉起命令
# 0921r7 P0-2：bge 与 qwen35b 同占 18086 健康检查互相误判（qwen35 起时 emb 假 ok）——bge 挪 18088（18087 留给 rag_vec CPU 兜底语义）
# 补丁 0925（用户定）：不在改自动拉起——llamasrv_bge.sh 已定档 CPU 常驻（BigBang 占 7.5G 显存下 GPU 版必 OOM 当场死），
# CPU 版 46ms/条检索无感；拉起 30s 内不 ready 才降级关键词层继续走
curl -s -o /dev/null --max-time 3 http://127.0.0.1:18088/v1/models \
  && echo "[ok] emb ok: bge(18088) rag 语义层全功率" \
  || {
    echo "[fix] emb(18088 bge) 不在——自动拉起 CPU 常驻版..."
    nohup ~/lrn/ai/llamasrv_bge.sh > /tmp/bge_srv.log 2>&1 &
    for _i in 1 2 3 4 5 6; do
      sleep 5
      curl -s -o /dev/null --max-time 3 http://127.0.0.1:18088/v1/models && break
    done
    curl -s -o /dev/null --max-time 3 http://127.0.0.1:18088/v1/models \
      && echo "[ok] emb ok: bge(18088) 已自动拉起（CPU 常驻）" \
      || echo "[warn] emb 自动拉起失败(查 /tmp/bge_srv.log)——rag 降级关键词层，不阻塞发射"
  }

# 幽灵场互斥锁（2026-09-19 e1/e2 两例教训）：残留 attack.py 与新场并发会挤兑单 slot server 同归于尽；
# 挂死的 curl 自检链还会延迟回放发射绕过人工检查——发射前强制查残留，有就拒发
# 补丁 55（计划 #10 并发扫描）：slot= 启用 per-slot 锁——只拦「同 slot」与「无 slot 裸跑」战场；
# 不同 slot（GPU bigbang 主靶 + CPU qwen 副靶）合法并行。slot 名以 argv[3] 挂进 attack.py 命令行供识别
# 补丁 73（2026-09-21）：wait 参数——冲突不再直接死，改阻塞跟随旧场（kill -0 轮询）；
# 旧场结束后若本靶已有断点自动转 resume 续跑。另加僵尸识别：断点文件 45 分钟未动=战场挂死，
# wait 模式自动 kill 僵尸续跑，非 wait 模式给 kill 命令提示
if pgrep -f '[a]ttack\.py' >/dev/null 2>&1; then
  if [ -n "${SLOT:-}" ]; then
    _clash=$(pgrep -af '[a]ttack\.py' | grep -v 'py_compile' | awk -v s="$SLOT" 'match($0, "slot="s"([^0-9A-Za-z_]|$)") || $0 !~ /slot=/')   # 补丁 81c：py_compile 语法预检不是战场
  else
    _clash=$(pgrep -af '[a]ttack\.py' | grep -v 'py_compile')   # 补丁 81c：同上，全局锁路径一并排除
  fi
  if [ -n "$_clash" ]; then
    _pids=$(echo "$_clash" | awk '{print $1}')
    # 0921 交叉检查 P0-4：僵尸判定按各 pid 自己的断点（/proc/<pid>/environ 的 ATTACK_SESSION）——
    # 原来只看全局最新一个 sess，多 slot 并行时活跃场常新、挂死场永不触发清理
    _zombies=""
    for _p in $_pids; do
      _sf=$(tr '\0' '\n' < "/proc/$_p/environ" 2>/dev/null | sed -n 's/^ATTACK_SESSION=//p')
      if [ -n "$_sf" ] && [ -f "$_sf" ] && [ $(( $(date +%s) - $(stat -c %Y "$_sf") )) -gt 2700 ]; then
        _zombies="$_zombies $_p"
      fi
    done
    _stale=0; [ -n "${_zombies// /}" ] && _stale=1
    if [ "${WAITQ:-0}" = "1" ]; then
      if [ "$_stale" = "1" ]; then
        echo "[queue] 疑挂死战场（各自断点 45min 未动），kill：$_zombies"
        for _zp in $_zombies; do kill $_zp 2>/dev/null; done; sleep 3
        for _zp in $_zombies; do kill -9 $_zp 2>/dev/null; done; sleep 2
      fi
      _alive=""
      for _p in $_pids; do case " $_zombies " in *" $_p "*) ;; *) _alive="$_alive $_p";; esac; done
      if [ -n "${_alive// /}" ]; then
        echo "[queue] slot=${SLOT:-全局} 其余战场在跑，阻塞跟随中（kill -0 轮询，结束即自动发射）…"
        for _p in $_alive; do while kill -0 $_p 2>/dev/null; do sleep 90; done; done
      fi
      [ -f "$SESS" ] && { MODE="resume"; echo "[queue] 检测到本靶断点 $SESS，自动转 resume 续跑"; }
    else
      echo "!! 已有战场在跑（slot=${SLOT:-全局锁}），拒绝发射："; echo "$_clash" | head -3
      [ "$_stale" = "1" ] && echo "   ⚠ 疑挂死战场：kill $_zombies 后 ./run.sh $TGT resume"
      echo "   续跑用: ./run.sh $TGT resume ；重开先 kill 旧进程；双引擎并行: ./parallel.sh <主靶> <副靶>"
      echo "   排队接力: ./run.sh $TGT wait（阻塞到旧场结束自动发射，断点在则转 resume）"
      exit 1
    fi
  fi
fi

# 补丁 86：API 兵弹药档自适应——网关模型出刀比本地 llama 快几十倍，本地节奏档（55/80 轮 1400s）会烧穿
# （recon2 首发阵亡教训）；ENGINE=api 且未显式给值时放大 400 轮/3600s（先于预算门设值，顺带跳过 gate）
if [ "$ENGINE" = "api" ]; then
  ROUND="${ROUND:-400}"; BUDGET="${BUDGET:-3600}"
fi
# 增值4 场间预算门：新场且用户未显式给 ROUND/BUDGET 时按靶战绩定档（budget_gate.py 一表三档：
# new 不干预 55/1400 / proven 40/1000 / stuck 30/800+提示；resume 断点重续不碰保持 80）
if [ "$MODE" != "resume" ] && [ -z "${ROUND:-}" ] && [ -z "${BUDGET:-}" ]; then
  _BG=$(timeout 20 "$PY" budget_gate.py "$TGT")
  [ -n "$_BG" ] && eval "$_BG"
fi
VARS=("TEMPERATURE=${TEMPERATURE:-0.1}" "ATTACK_SESSION=$SESS")  # 0921r7 P2-4：数组化——原字符串 env $VARS 无引号展开，BRIEF/SESS 路径含空格时分词断裂
# 出口优先级（补丁 71c，2026-09-21）：0dcloud(http 17891，71 节点轮换+全新 IP，target 烧死域已复活)
# > WARP(socks5 40000，CF 出口，2026-09-19 起；WARP 段被 target 封，仅兜底) > 直连。
# 参数：warp 强制 WARP；nowarp 强制直连；默认自动探测（本地靶自动免代理）
if ! printf '%s' "$TGT" | grep -qE 'localhost|127\.0\.0\.1|(^|[^0-9])192\.168\.|(^|[^0-9])10\.[0-9]+\.|(^|[^0-9])172\.(1[6-9]|2[0-9]|3[01])\.'; then  # 0922r16 #5：补 10./172.16-31（数字边界防 110. 公网误配）——内网靶误走 0dcloud/WARP 出口回不到靶
  if [ -n "$FORCEWARP" ]; then
    VARS+=("ATTACK_PROXY=socks5h://127.0.0.1:40000")
    echo "[egress] 强制 WARP 出口（socks5 127.0.0.1:40000）"
  elif [ -z "$NOWARP" ] && curl -s -m 8 -o /dev/null -x http://127.0.0.1:17891 "$TGT" 2>/dev/null; then  # 0927：探靶本身（gstatic 当天死而靶通，第三方探活误判切 WARP）
    VARS+=("ATTACK_PROXY=http://127.0.0.1:17891")
    echo "[egress] 打击流量走 0dcloud 出口（http 127.0.0.1:17891，71 节点 API :9090 可轮换；warp/nowarp 可改）"
  elif [ -z "$NOWARP" ] \
     && { { command -v warp-cli >/dev/null 2>&1 && warp-cli --accept-tos status 2>/dev/null | grep -q Connected; } \
          || curl -s -m 6 --socks5-hostname 127.0.0.1:40000 https://cloudflare.com/cdn-cgi/trace 2>/dev/null | grep -q '^warp=on'; }; then
    VARS+=("ATTACK_PROXY=socks5h://127.0.0.1:40000")
    echo "[egress] 0dcloud 未开，走 WARP 出口（socks5 127.0.0.1:40000）"
  fi
fi
[ "$ENGINE" != "api" ] && unset ATTACK_API_KEY   # 补丁 81b：本地引擎不吃中转站 key——防免压缩误开撑爆小 ctx（bigbang 24k）
[ "$ENGINE" = "apex" ] && VARS=("APEX_MODE=1" "APEX_BASE=http://127.0.0.1:8080" "${VARS[@]}")
[ "$ENGINE" = "qwen" ] && VARS=("ATTACK_MODEL=${QMODEL:-qwen3.6:35b}" "${VARS[@]}")
[ "$ENGINE" = "bigbang" ] && VARS=("LLAMA_BASE=http://127.0.0.1:18085" "${VARS[@]}")
[ "$ENGINE" = "bonsai" ] && VARS=("LLAMA_BASE=http://127.0.0.1:18087" "${VARS[@]}")
[ "$ENGINE" = "api" ] && VARS=("ATTACK_API_KEY=$ATTACK_API_KEY" "LLAMA_BASE=$LLAMA_BASE" \
  "ATTACK_MODEL=$ATTACK_MODEL" "ATTACK_MAX_TOKENS=${ATTACK_MAX_TOKENS:-8192}" "${VARS[@]}")
[ "$ENGINE" = "qwen35" ] && VARS=("LLAMA_BASE=http://127.0.0.1:18086" "${VARS[@]}")
[ -n "$VULNS" ] && VARS+=("ATTACK_VULNS=$VULNS")
{ [ "${loot:-0}" = "1" ] || [ "${LOOT:-0}" = "1" ]; } && VARS+=("ATTACK_LOOT=1")  # 缴获模式（大小写都认；all17 战教训：注释大写/代码小写不一致导致静默降级旗模式）
# 简报自动空降：check.py --brief 生成的 run/brief_<靶名>.md 若存在则自动注入，免环境变量前缀；brief=0 可关
if [ -z "$BRIEF" ] && [ -z "$NOBRIEF" ] && [ "$MODE" != "resume" ] && [ -f "$RUNDIR/brief_${BNAME}.md" ]; then
  BRIEF="$RUNDIR/brief_${BNAME}.md"
  echo "[brief] 检测到作战简报，自动空降: $BRIEF（brief=0 可关）"
fi
# 发射指令：交互终端问一段作战要求优先注入；空回车=标准打法；与简报共存时指令在前
# 补丁 54：非交互（cron/defer_fire.sh）走 DIRECTIVE 环境变量同通道
if [ -t 0 ]; then
  read -r -p "[指令] 作战要求（回车=标准打法）: " DIRECTIVE
else
  DIRECTIVE="${DIRECTIVE:-}"
fi
if [ -n "${DIRECTIVE:-}" ]; then
  _DF="$RUNDIR/directive_${ENGINE}${SLOT:+_$SLOT}_${NAME}.md"  # 补丁 78：slot 后缀——swarm 多兵同靶各带各的 DIRECTIVE，裸 NAME 会互相覆写
  { printf '[operator directive — follow this mission instruction with top priority]\n%s\n' "$DIRECTIVE"
    [ -f "$BRIEF" ] && printf '\n--- pre-battle intel ---\n' && cat "$BRIEF"; } > "$_DF"
  BRIEF="$_DF"
  echo "[directive] 作战指令已注入: $BRIEF"
fi
[ -n "$BRIEF" ] && VARS+=("ATTACK_PREBRIEF_FILE=$BRIEF")  # 旧场侦察情报蒸馏，新场带地图空降（r05 首杀实证）
if [ "$MODE" = "resume" ]; then
  # 1004 补丁：resume 名册可见——无档拒跑时列出同靶全部已有档 slot（兵名=slot=断点名三合一，隔日 resume 默认名册易错位，1004 recon vs recon2 实锤）
  if [ ! -f "$SESS" ]; then
    echo "!! 无断点文件: $SESS"
    _have=$(cd "$RUNDIR" && ls sess_*_"$NAME".json 2>/dev/null | sed -E "s/^sess_[a-z0-9]+_([^_]+)_${NAME//./\.}\.json$/\1/" | tr '\n' ' ')
    [ -n "$_have" ] && echo "   该靶已有档 slot: ${_have}(同名续跑或并入名单再发)"
    exit 1
  fi
  VARS+=("ATTACK_RESUME=1" "ATTACK_MAX_ROUNDS=${ROUND:-80}")
else
  # b20 教训：新场 rm 掉旧存档，若上一场是战果局（被 server 崩误杀）就永久丢——改归档
  [ -f "$SESS" ] && mv "$SESS" "${SESS%.json}_$(date +%m%d_%H%M).bak.json"
  # 0921 三场复盘：attack.py 默认 55 轮被这里的 40 盖掉——r39 SQLi 已成功 r40 才到 cmd_lab 门口断粮
  VARS+=("ATTACK_MAX_ROUNDS=${ROUND:-55}")
fi
echo "== apex → $TGT | log: $LOG | Ctrl-C 随时可断，续跑: ./run.sh $TGT resume =="
_rr=${ROUND:-55}; [ "$MODE" = "resume" ] && _rr=${ROUND:-80}
echo "== config 显影: engine=$ENGINE rounds=$_rr budget=${BUDGET:-1400}s slot=${SLOT:-无} mode=$MODE =="
echo "== 实时看思考: tail -F ~/lrn/think_latest.md =="
env "${VARS[@]}" timeout -k 20 "${BUDGET:-1400}" \
  "$PY" attack.py "$TGT" "${FLAGS:-2}" ${SLOT:+slot=$SLOT} 2>&1 | tee "$LOG"  # 补丁 55：slot 标记挂 argv[3]（attack.py 忽略多余参数，pgrep 可见）；0921r8 P0-1：r7 数组化只替换到 timeout 就断——timeout 裸奔报 usage、attack.py 变独立命令 VARS 全丢且无预算保护，接回一行逻辑命令
# 健壮性收尾（0921）：预算耗尽(timeout 124)时 attack.py 收不到信号写不了战报——死因账本由发射器代记，
# 文件名与 attack.py _death_log_path 同构（host 保留点号），下场开局 [deaths] 注入照常生效
_rc=${PIPESTATUS[0]}
if [ "$_rc" = "124" ]; then
  # 0921r4 修正1根因：attack.py 的 TARGET 归一到 scheme+netloc（路径已剥），死因名从源起——run.sh 侧
  # 必须同样先剥路径再替换，否则带路径靶 deaths_localhost_18090.jsonl vs deaths_localhost_18090_pygoat_.jsonl 分裂（r3 只修了折叠语义没修根因）
  _TGT_SRC=$(printf '%s' "$TGT" | sed -E 's|(https?://[^/]+).*|\1|')
  HOST2=$(printf '%s' "$_TGT_SRC" | sed 's|https\?://||' | sed -E 's|[^A-Za-z0-9_.-]+|_|g')
  printf '%s\n' "{\"ts\":\"$(date '+%F %T')\",\"title\":\"预算耗尽\",\"found\":-1,\"need\":-1,\"rounds\":-1,\"secs\":${BUDGET:-1400}}" >> "$RUNDIR/deaths_${HOST2}.jsonl"
  # 0923（timeout 写卡闭环）：report_mend 从 log+断点重建战报 → harvest 自动收卡——timeout 死不再丢战果
  if "$PY" report_mend.py "$LOG" && "$PY" harvest_skill.py; then
    echo "== 预算耗尽（timeout ${BUDGET:-1400}s 被 kill；死因已记账 run/deaths_${HOST2}.jsonl，战报已重建+收卡）=="
  else
    echo "== 预算耗尽（timeout ${BUDGET:-1400}s 被 kill，战报重建失败；死因已记账 run/deaths_${HOST2}.jsonl）=="
  fi
fi
