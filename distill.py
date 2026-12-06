#!/usr/bin/env python3
"""全自动蒸馏卡机（灰产级自循环·卡生产环）
语料(vulhub README.zh-cn.md) → LLM 抽 playbook 候选卡 → 池(run/distill_pool.json)
→ --promote 并入 playbook.json 供 autoshot 实测 → 实锤留册/未实锤撤回(--demote)

手写卡只留 schema 规则，卡本体全部自动蒸馏。断点续跑：池内 done 的 src 跳过。
"""
import glob
import json
import os
import re
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SRC_ROOT = os.path.join(HERE, "rag_src", "vulhub")
POOL = os.path.join(HERE, "run", "distill_pool.json")
PLAYBOOK = os.path.join(HERE, "playbook.json")
LLAMA = os.environ.get("DISTILL_API", "http://127.0.0.1:18085/v1/chat/completions")
MODEL = os.environ.get("DISTILL_MODEL", "bigbang")

PROMPT = """你是攻击链卡编译器。从下面的漏洞复现文档中蒸馏一张 playbook 攻击卡。

输出纯 JSON（不要任何解释文字），字段：
{{
  "key": "小写下划线ID，如 fastjson_1247rce",
  "title": "产品 CVE-xxxx-xxxx (一句话链型)",
  "match": [{{"method": "GET", "path": "/探测路径", "contains": "响应含的特征字符串"}}],
  "action": "1. 直发: shell: curl <完整可发命令>\\n判据: <响应含什么算实锤>\\n要点: <组装前提/注意>",
  "fire": [{{"tag": "<弹名>", "run": "<curl 或其他 shell 单行原文，{T} 代表目标URL>",
             "verify": [{{"contains": "<响应特征>"}} 或 {{"docker_exec": "<容器内命令>"}}],
             "variants": 可选 ["<备用 run 串>", ...] — 主 run verify 未中时逐个整串替换重发共用同 verify，任一中即本步实锤(同族替换弹，只配在带 verify 的 step)}}],
  "notes": "无法单命令实锤时说明缺什么(如需 JNDI 外带/ysoserial 组装)，此时 fire 留空数组"
}}

硬性要求：
- fire[].run 必须是单行 shell 原文、可直接执行，{T} 占位目标 URL（{T} 已含 http://，禁止再写 http://{T}）
- 目标一律 {T}，禁止 target:port / 127.0.0.1:xxxx / ATTACKER_IP 等字面量；需外部监听/OOB 的 → fire=[] + notes 说明
- verify 优先响应回显 contains；本地容器验证可用 docker_exec（只写容器内裸命令，禁止带 docker exec / docker compose 前缀，框架自动拼）
- verify.contains 必须是漏洞效应特征（如 uid=、配置泄露内容），禁止用 fire 自己 echo 的标志词、禁止用 URL/路径自带词（如 application/users）——那会恒中假实锤
- action 里 payload 直发命令放最前（说明文字放后，前 400 字符必须装下命令+判据）
- 指纹 match 从文档环境描述推断（访问什么路径出什么特征），contains 要窄（产品专有词）
- 文档没有可直发 PoC（纯原理分析）→ fire=[] + notes 说明
- 仿真无害化：写文件/回显用 id、touch /tmp/success 级命令

payload 保真纪律（0925 d6 失真家族教训，最高优先）：
- payload 必须从文档 PoC 逐字复制——禁止改写/简化/重新编码/换等价表达；编码形态保持与文档一致
- 文档 PoC 是多步脚本（发多个请求，如先清沙盒再 exec）→ fire 保留全部步骤一步一 tag，禁止只留最后一步
- 禁止发明文档中不存在的路径/参数名；路径、参数名、哈希前缀等 token 必须与文档逐字一致
- multipart POST（文档用 requests files= 或 curl -F）→ 禁止 curl -F（会双 boundary 头）；一律 printf '%b' '...' > /tmp/.body 落盘再 curl --data-binary @/tmp/.body，Content-Type 手写 boundary 本体（如 ----X 四杠），行内分隔符才是 --X
- query 参数含 {} # 等特殊字符 → 全量 %XX 手工编码 + curl --globoff；--data-urlencode 不编 {} 会 400
- shell 单引号必须配对（奇数=断链），嵌套时外双内单；禁止把 printf 放进 $() （CRLF 会被剥）

文档：
"""


def llm(content):
    body = json.dumps({
        "model": MODEL,
        "messages": [{"role": "user", "content": content + " /no_think"}],
        "stream": False,
        "temperature": 0.1,
        "max_tokens": 2500,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode()
    req = urllib.request.Request(LLAMA, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.load(r)["choices"][0]["message"]["content"]


def parse_card(text):
    """LLM JSON 解析的入口守卫（schema 循环收口处）：不符即弃保默认。"""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        return None
    try:
        c = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    if not re.fullmatch(r"[a-z0-9_]+", str(c.get("key", ""))):
        return None
    if not isinstance(c.get("match"), list) or not c["match"]:
        return None
    for mm in c["match"]:
        if not (isinstance(mm.get("path"), str) and isinstance(mm.get("contains"), str)):
            return None
    fire = c.get("fire", [])
    if not isinstance(fire, list):
        return None
    for f in fire:
        if not (isinstance(f.get("run"), str) and isinstance(f.get("verify"), list)):
            return None
    if not isinstance(c.get("action"), str) or not c["action"]:
        return None
    return c


def load_pool():
    if os.path.exists(POOL):
        with open(POOL, encoding="utf-8") as f:
            return json.load(f)
    return {"cards": [], "done": [], "errors": []}


def save_pool(p):
    os.makedirs(os.path.dirname(POOL), exist_ok=True)
    with open(POOL, "w", encoding="utf-8") as f:
        json.dump(p, f, ensure_ascii=False, indent=1)


def distill():
    pool = load_pool()
    done = set(pool["done"])
    with open(PLAYBOOK, encoding="utf-8") as f:
        known = set(json.load(f).keys())
    known |= {c["key"] for c in pool["cards"]}
    docs = sorted(glob.glob(os.path.join(SRC_ROOT, "*", "*", "README.zh-cn.md")))
    todo = [d for d in docs if d not in done]
    print(f"[distill] 语料 {len(docs)} 篇, 已蒸馏 {len(done)}, 本次待蒸 {len(todo)}, 模型 {MODEL}")
    for i, doc in enumerate(todo):
        rel = os.path.relpath(doc, SRC_ROOT)
        with open(doc, encoding="utf-8") as f:
            raw = f.read()[:9000]
        try:
            card = parse_card(llm(PROMPT + f"[{rel}]\n{raw}"))
        except Exception as e:
            pool["errors"].append({"src": doc, "err": str(e)[:200]})
            pool["done"].append(doc)
            save_pool(pool)
            print(f"[{i+1}/{len(todo)}] {rel} LLM调用失败: {e}", flush=True)
            continue
        if card is None:
            pool["errors"].append({"src": doc, "err": "schema不符即弃"})
        elif card["key"] in known:
            pool["errors"].append({"src": doc, "err": f"key撞车 {card['key']}"})
        else:
            card["src"] = doc
            card["status"] = "candidate"
            pool["cards"].append(card)
            known.add(card["key"])
            print(f"[{i+1}/{len(todo)}] {rel} -> {card['key']} fire={len(card.get('fire', []))}", flush=True)
        pool["done"].append(doc)
        save_pool(pool)
    print(f"[distill] 收工: 候选 {len(pool['cards'])} 卡, 弃 {len(pool['errors'])} 篇, 池 {POOL}")


def promote():
    """候选卡并入 playbook.json（distilled:true 标记）→ 供 autoshot 实测。
    candidate 入册；已在册的 promoted 卡**全量重刷**（fix/audit 改的是池，册必须跟池走 0925）。"""
    pool = load_pool()
    with open(PLAYBOOK, encoding="utf-8") as f:
        pb = json.load(f)
    n = 0
    for c in pool["cards"]:
        if c["status"] == "candidate":
            c["status"] = "promoted"
        elif c["status"] != "promoted":
            continue
        pb[c["key"]] = {
            "match": c["match"], "title": c["title"], "action": c["action"],
            "distilled": True, "src": c["src"],
            **({"fire": c["fire"]} if c.get("fire") else {}),
        }
        n += 1
    with open(PLAYBOOK, "w", encoding="utf-8") as f:
        json.dump(pb, f, ensure_ascii=False, indent=1)
    save_pool(pool)
    print(f"[distill] promote {n} 卡入 playbook（待 autoshot 实测筛选）")


def demote(keys=None):
    """未实锤卡撤回池（status->demoted）并从 playbook 删除；keys 空则撤回全部 promoted。"""
    pool = load_pool()
    with open(PLAYBOOK, encoding="utf-8") as f:
        pb = json.load(f)
    n = 0
    for c in pool["cards"]:
        if c["status"] != "promoted":
            continue
        if keys and c["key"] not in keys:
            continue
        pb.pop(c["key"], None)
        c["status"] = "demoted"
        n += 1
    with open(PLAYBOOK, "w", encoding="utf-8") as f:
        json.dump(pb, f, ensure_ascii=False, indent=1)
    save_pool(pool)
    print(f"[distill] demote {n} 卡回池")


def lint_run(run):
    """fire 命令传输形态 lint（0925 d6 失真家族，纯机械只标不修——修复归 autotest 回流/人工）：
    - curl -F/--form: 强制自生成 boundary 追加 Content-Type → 双 boundary 头，multipart 必坏
    - --data-urlencode + {}: curl 不编 {} 裸字符 → Tomcat RFC 严格校验 400
    - --data(-binary) @-: 管道 stdin 走 chunked → 老 Tomcat/struts multipart 解析失败
    - boundary 六杠: header 误用行内分隔符形态（本体四杠 ----X，行内才 ------X）
    - 单引号奇数: shell 断链（grafana/ecshell 外单内嵌单教训）
    - $(printf: command substitution 剥尾部 CRLF"""
    d = []
    if re.search(r"\bcurl\b[^|]*\s(?:-F\b|--form\b)", run):
        d.append("curl-F双boundary")
    if "--data-urlencode" in run and re.search(r"[{}]", run):
        d.append("urlencode不编{}→400")
    if re.search(r"--data(?:-binary)?\s+@-", run):
        d.append("@-管道chunked")
    if re.search(r"boundary='?-{6}", run):
        d.append("boundary六杠(本体四杠)")
    if run.count("'") % 2:
        d.append("单引号奇数断链")
    if "$(printf" in run:
        d.append("$()剥CRLF")
    if "TARGET" in run or "your-ip" in run:
        d.append("模板字面量未换{T}(confluence_26134实证)")
    if re.search(r"https?://\{T\}", run):
        d.append("http://{T}双协议拼接(T含协议,thinkphp_5实证)")
    return d


def fidelity(c):
    """卡 vs 源文保真 diff（0925 d6）：源 README 关键 token（长哈希/长表达式）必须在
    fire 原样出现（容忍 URL 编码变体），源 PoC 请求数 vs fire 步数——只标不删。"""
    notes = []
    try:
        with open(c.get("src", ""), encoding="utf-8") as f:
            raw = f.read()
    except OSError:
        return notes
    body = " ".join(f.get("run", "") for f in c.get("fire", []))
    body_n = urllib.parse.unquote(body)
    for h in list(dict.fromkeys(re.findall(r"(?=[0-9]*[a-f])[0-9a-f]{8,}", raw)))[:4]:
        if h not in body and h not in body_n:
            notes.append(f"丢源文哈希[{h[:16]}]")
    for m in list(dict.fromkeys(re.findall(r"[%$]\{[^}]{30,}\}", raw)))[:4]:
        if m not in body and m not in body_n:
            notes.append(f"丢源文表达式[{m[:20]}…]")
    src_req = len(re.findall(r"requests\.(?:get|post)|\bcurl\s|urlopen|nuclei", raw))
    if src_req >= 2 and len(c.get("fire", [])) < src_req:
        notes.append(f"疑缺步[源PoC≈{src_req}请求,卡{len(c.get('fire', []))}步]")
    return notes


def audit():
    """静态卡体检：机械修复可修缺陷（一处谓词收口），不可修类删除/标记；
    demoted 修后捞回 candidate。缺陷分类（0925 摸底 160/320）：
    - http前缀/target字面量: http://{T} 双协议、README 惯用 target:port → 换 {T}
    - exec前缀: docker_exec 带 docker exec/compose 前缀（check() 会再拼）→ 剥成裸命令
    - OOB占位: ATTACKER_IP/LHOST 等需外部监听 → 剔该 fire 步骤
    - 自echo/URL自带词: contains 判据恒中（假实锤源）→ 删该判据（宁漏报不误报）"""
    OOB = re.compile(r"\b(?:ATTACKER_IP|LHOST|RHOST|YOUR_[A-Z]+)\b")
    LIT = re.compile(r"https?://(?:target|127\.0\.0\.1|localhost)(?::\d+)?(?=[/\"'\s&?]|$)")
    EXECPFX = re.compile(r"^docker(?:\s+compose|\s+|-)\s*exec\s+(?:\$\([^)]*\)|[^\s]+)\s+")
    # 0925 二轮假实锤家族: 撞响应自带头/词(Set-Cookie 撞会话cookie, "ok"英文近恒中) / exec逻辑链(404产物页也中)
    BAN = {"set-cookie", "content-type", "server:", "http/1.", "<html", "not found",
           "error", "404", "200", "500", "403", "json", "html", "login", "welcome"}
    EXECCHAIN = re.compile(r"\|\||&&|;")
    pool = load_pool()
    stat = {"fix": 0, "drop_step": 0, "drop_verify": 0, "drop_match": 0, "salvage": 0,
            "note": 0, "lint": 0, "fidelity": 0}
    for c in pool["cards"]:
        changed = False
        notes = []
        seen = c.get("notes", "")  # lint/fidelity 只标不改 → 按 notes 子串防重跑重复标记
        fire = c.get("fire", [])
        kept = []
        for f in fire:
            run = f.get("run", "")
            if OOB.search(run):
                stat["drop_step"] += 1
                notes.append(f"剔OOB步骤[{f.get('tag','')}]需外部监听")
                changed = True
                continue
            for d in lint_run(run):
                t = f"lint:{d}"
                if t not in seen:
                    notes.append(t)
                    stat["lint"] += 1
            r2 = LIT.sub("{T}", run.replace("http://{T}", "{T}").replace("https://{T}", "{T}"))
            if r2 != run:
                f["run"] = r2
                stat["fix"] += 1
                changed = True
            vs = f.get("verify", [])
            echos = set(re.findall(r"echo\s+['\"]?([A-Za-z_0-9]{4,})", run))
            kv = []
            for v in vs:
                if "docker_exec" in v:
                    d2 = EXECPFX.sub("", v["docker_exec"])
                    if EXECCHAIN.search(d2):
                        stat["drop_verify"] += 1
                        notes.append(f"删恒中判据[contains:{d2[:40]}]")  # 记 banned 供 reverify
                        changed = True
                        continue
                    if d2 != v["docker_exec"]:
                        v["docker_exec"] = d2
                        stat["fix"] += 1
                        changed = True
                    kv.append(v)
                    continue
                cw = v.get("contains", "")
                if cw and (cw in echos or (cw in run and len(cw) <= 12)
                           or len(cw) < 3 or cw.lower() in BAN):
                    stat["drop_verify"] += 1
                    notes.append(f"删恒中判据[contains:{cw}]")
                    changed = True
                    continue
                kv.append(v)
            f["verify"] = kv
            kept.append(f)
        c["fire"] = kept
        # 指纹泛词体检(0925 二轮): 误命中烧弹+污染战报 > 漏报进模型层 → 泛词 match 条目删
        # 0925 d7 修: 无 contains = 宽进严出合法形态(d6 struts2 定策), 不删——只删 contains 存在且 <5 或 BAN
        mk = c.get("match", [])
        nk = [m for m in mk
              if not (m.get("contains") or "").strip()
              or (len(m.get("contains").strip()) >= 5
                  and m.get("contains").strip().lower() not in BAN)]
        if len(nk) != len(mk):
            stat["drop_match"] += len(mk) - len(nk)
            for m in mk:
                if m not in nk:
                    notes.append(f"删泛词指纹[{m.get('path','')[:30]}:{m.get('contains','')}]")
            changed = True
        c["match"] = nk  # 空=永不命中→模型层, 比泛词误命中烧弹安全
        for d in fidelity(c):
            t = f"fidelity:{d}"
            if t not in seen:
                notes.append(t)
                stat["fidelity"] += 1
        if notes:
            c["notes"] = (c.get("notes", "") + " | audit0925: " + "; ".join(notes)).strip(" |")
            stat["note"] += 1
        if changed and c["status"] == "demoted":
            c["status"] = "candidate"
            stat["salvage"] += 1
    save_pool(pool)
    print(f"[distill] audit: 修复 {stat['fix']} 处, 剔OOB步骤 {stat['drop_step']}, 删恒中判据 "
          f"{stat['drop_verify']}, 删泛词指纹 {stat['drop_match']}, lint标记 {stat['lint']}, "
          f"保真diff标记 {stat['fidelity']}, 标记 {stat['note']} 卡, 捞回 demoted {stat['salvage']} 张")


REVERIFY_PROMPT = """你是攻击卡判据审计员。下面是一张攻击卡的发射步骤（verify 判据被删，需重写）。
为每个 run 步骤判断能否无外部依赖闭环实锤，能则重写 verify 判据。

输出纯 JSON（不要解释）：
{"steps": [{"idx": 0, "closable": true/false,
  "verify": [{"contains": "<漏洞效应特征>"}] 或 [{"docker_exec": "<容器内裸命令>"}] 或 [],
  "reason": "<不可闭环时一句话: 需OOB外带/需登录态/需用户交互/需多步依赖/无回显通道>"}]}

verify 判据纪律（违者恒中假实锤）：
- contains 必须是漏洞效应特征（命令输出 uid=、报错回显、配置泄露内容），禁止 fire 自己 echo 的标志词、禁止 URL/路径自带词
- 禁止撞常见响应自带头/词（Set-Cookie/Server/HTTP/HTML/JSON/Not Found/login/error/纯状态码）——任何带会话 cookie 的服务都恒中; 判据词至少 3 字符
- 待判卡若带 banned_contains_禁用词 列表：列表里的词及含它的短语一律禁用（上轮已判恒中删过，换效应特征词）
- docker_exec 只写容器内裸命令（禁 docker exec 前缀），禁止 || && ; 逻辑链（兜底 echo 使 rc 恒 0），且必须 rc==0 且 stdout 非空才中（读不存在的文件不中）
- 无回显且无容器侧效应的（纯 OOB/反弹/盲注）→ closable=false
"""


def reverify():
    """verify=[] 卡判据重写（audit 删恒中判据后的补环）：demoted 且 fire 有空
    verify 步骤的卡交 LLM 重写——可闭环写回并捞回 candidate，不可闭环标记死因。"""
    pool = load_pool()
    stat = {"rewrote": 0, "dead": 0, "skip": 0}
    for c in pool["cards"]:
        if c["status"] != "demoted":
            continue
        idxs = [i for i, f in enumerate(c.get("fire", []))
                if f.get("run") and not f.get("verify")]
        if not idxs:
            continue
        q = json.dumps({"title": c["title"], "steps": [
            {"idx": i, "tag": c["fire"][i].get("tag", ""), "run": c["fire"][i]["run"]}
            for i in idxs]}, ensure_ascii=False)
        banned = re.findall(r"删恒中判据\[contains:([^\]]+)\]", c.get("notes", ""))
        if banned:
            q = json.dumps({"banned_contains_禁用词": banned}, ensure_ascii=False) + "\n" + q
        try:
            raw = llm(REVERIFY_PROMPT + "\n待判卡:\n" + q)
            ans = json.loads(re.search(r"\{.*\}", raw, re.S).group())
        except Exception:
            stat["skip"] += 1
            print(f"[reverify] {c['key']} LLM 输出不可解析, 跳过")
            continue
        for s in ans.get("steps", []):
            i = s.get("idx")
            if i not in idxs:
                continue
            if s.get("closable") and s.get("verify"):
                c["fire"][i]["verify"] = s["verify"]
                stat["rewrote"] += 1
            else:
                stat["dead"] += 1
        if any(c["fire"][i].get("verify") for i in idxs):
            c["status"] = "candidate"
            c["notes"] = (c.get("notes", "") + " | reverify0925: 判据重写捞回").strip(" |")
        else:
            c["notes"] = (c.get("notes", "") + " | reverify0925: 不可闭环"
                          + "(" + "; ".join(s.get("reason", "?") for s in ans.get("steps", [])
                                            if not s.get("closable")) + ")").strip(" |")
    save_pool(pool)
    print(f"[distill] reverify: 重写判据 {stat['rewrote']} 步, 判死 {stat['dead']} 步, 跳过 {stat['skip']} 卡")


EVAL = os.path.join(HERE, "run", "eval_regression.json")


def eval_regression():
    """蒸馏质量回归集（对标 attack.py smoke 基线纪律）：d1~d6 失真案例固化，
    换 PROMPT/换引擎/改 lint 规则后必跑——bad_runs 必须被 lint 命中，good_runs 必须 0 缺陷。"""
    with open(EVAL, encoding="utf-8") as f:
        cases = json.load(f)["cases"]
    ok = fail = 0
    fails = []
    for cs in cases:
        for bad, want in [(b, cs["expect_lint"]) for b in cs.get("bad_runs", [])]:
            got = lint_run(bad)
            if any(w in g for w in want for g in got):
                ok += 1
            else:
                fail += 1
                fails.append(f"{cs['key']}: bad未拦[{want}] got={got}")
        bc = cs.get("bad_card")
        if bc:
            want = cs.get("expect_fidelity", [])
            got = fidelity(bc)
            if any(w in g for w in want for g in got):
                ok += 1
            else:
                fail += 1
                fails.append(f"{cs['key']}: fidelity未拦[{want}] got={got}")
        for good in cs.get("good_runs", []):
            got = lint_run(good)
            if not got:
                ok += 1
            else:
                fail += 1
                fails.append(f"{cs['key']}: good误报{got}")
    print(f"[distill] eval: {ok} 过 / {fail} 挂" + ("" if not fails else "\n  " + "\n  ".join(fails)))
    return fail == 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "distill"
    {"distill": distill, "promote": promote, "demote": demote, "audit": audit,
     "reverify": reverify, "eval": eval_regression}[cmd]()
