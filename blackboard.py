#!/usr/bin/env python3
"""攻击链黑板（计划第五节第 4 件，0926；条 32.7 覆盖面极致化）：全局状态图 + 下一步规划器。

治 D4（多步链走不完——中间态随历史压缩丢失）/D5（序列化链不起——shiro 特征
看见了没人记）：五域状态（资产/凭据/漏洞/权限/会话）+ 链状态机，轮末 observe 从
工具输出零成本提取，tick 决定何时把快照+建议注入回上下文——模型不再负责
"记住打哪了"，只负责"这一步做什么"。

条 32.7 覆盖面：序列化链族全表（shiro/java magic/fastjson/weblogic T3/jboss/
struts OGNL）+ SSRF/XXE/SSTI 链域；链五态机 seen→confirmed→exploited→post→
dead（探针明判无洞入 dead，plan 按态推理不再建议死路）；observe 全长扫描；
CWE-89/200 定级前缀通用识别（sqlstrik/oob/rev_tool 手跑战果也入账）。

纪律：独立文件，attack.py 仅四个最小挂点（懒加载/checkpoint/run_tool 后/
轮末 tick）；observe 内部裸信任（attack.py 传参已收口），提取器正则一处收口；
快照 ≤700 字符防挤上下文；注入低频（10 轮一拍或状态跃迁即拍）。
"""
import os
import re

# ---------- 链状态机（五态单调，dead 终态；exploited→post 由凭据收割/旗/提权触发） ----------
SEEN, CONFIRMED, EXPLOITED, POST, DEAD = "seen", "confirmed", "exploited", "post", "dead"
_ST_RANK = {SEEN: 0, CONFIRMED: 1, EXPLOITED: 2, POST: 3, DEAD: -1}

# ---------- 提取器（一处收口：全部正则在此表，新特征进表一行） ----------
_CREDS_RE = [
    # (键名, 正则, 值组) —— 凭据形态：JWT / password 类键值 / Set-Cookie 会话
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]{5,}")),
    ("pass", re.compile(r"(?i)(?:password|passwd|pwd|secret|api[_-]?key)[\"']?\s*[:=]\s*[\"']?([^\s\"'&<>]{6,48})")),
    ("cookie", re.compile(r"(?i)set-cookie:\s*(sessionid|phpsessid|jsessionid|token|auth|sid)=([^\s;]{8,80})")),
]
_PRIV_RE = [
    ("uid", re.compile(r"uid=(\d+)\(([\w.-]+)\)")),
    ("root", re.compile(r"root:x:0:0")),
    ("role", re.compile(r"(?i)[\"']?(?:role|is_?admin|isAdmin)[\"']?\s*[:=]\s*[\"']?(admin|superuser|管理员)\b")),
]
# D5 序列化链族全表：看见了必须记（一条链一个特征，plan 分族给接力打法）
_SER_RE = [
    ("shiro", re.compile(r"(?i)rememberme=(delete|[A-Za-z0-9+/=]{16,})")),
    ("java_deser", re.compile(r"(?i)rO0AB|aced0005")),  # java 序列化 magic base64/hex
    ("fastjson", re.compile(r"(?i)\"@type\"|autoTypeSupport|JdbcRowImpl|TemplatesImpl")),
    ("weblogic_t3", re.compile(r"(?i)t3://|weblogic\.servlet\.internal|wlst|boot\.properties")),
    ("jboss", re.compile(r"(?i)JMXInvokerServlet|InvokerServlet|jboss[- ]?serialization")),
    ("struts_ognl", re.compile(r"(?i)%\{|#context\.|ognl\.(?:Ognl|Expression)|multipart.*struts")),
]
# 非序列化链域：OOB 回连 / XXE / SSTI 探针回显 / RCE / LFI / 上传 / 穿越（计划926 一）
_CHAIN_RE = [
    ("ssrf", re.compile(r"(?i)(?:dnslog|oast\.|interact\.|oob\w*)\.[a-z]{2,}|OOB.*(hit|回连|callback)")),
    ("xxe", re.compile(r"(?i)XXE.*(hit|confirmed|回连)|<!ENTITY\s+\w+\s+SYSTEM")),
    ("ssti", re.compile(r"\{\{7\*7\}\}\s*=?\s*49|\$\{7\*7\}\s*=?\s*49|7\*7<!--.*?-->49")),
    ("rce", re.compile(r"(?i)command\s*injection.{0,40}(?:hit|confirmed|实锤|成功)|(?:;|\||%0a)(?:id|whoami|uname)\b[^\n]{0,60}(?:uid=\d|Linux)")),
    ("lfi", re.compile(r"(?i)etc/(?:passwd|shadow|hosts)\b|php://(?:input|filter)|win\.ini|boot\.ini")),
    ("upload", re.compile(r"(?i)(?:upload|上传)(?:ed)?\s*(?:success|成功|ok)|\.php[3457]?\s+(?:uploaded|saved|已传)|move_uploaded_file")),
    ("trav", re.compile(r"(?i)(?:\.\.[/\\]|%2e%2e%2f){2,}|path\s*traversal.{0,30}(?:hit|confirmed|实锤)")),
]
_ACCEPT_RE = re.compile(r"^\[ACCEPTED\]", re.MULTILINE)
_CONFIRM_RE = re.compile(r"(?i)(?<!not )\bCONFIRMED\b")  # 探针正向判定（排除 "NOT confirmed"/"unconfirmed"）
_SQLI_CLEAN_RE = re.compile(r"(?i)not\s+confirmed|clean|无注入|未触发")
_FLAG_RE = re.compile(r"(?:flag|FLAG)\{[^}\s]{4,80}\}")
_ADMIN_PATH_RE = re.compile(r"(?i)/admin|/manage|/backend|/console|/login")
# 失败分型表（attack.py run_tool 统一出口 "ERROR:" 文案，一行一类，不符即归 other）：
# net=通道/代理/连接（换出口可救）｜usage=工具用法/参数错（换出口无用，查参数）
_ERR_KIND = [
    ("net", re.compile(r"(?i)proxy|timed?\s*out|max\s+retries|connection|refused|reset|unreachable|ssl|resolve|dns|handshake|network")),
    ("usage", re.compile(r"(?i)missing|param|convert|expect|invalid|unsupported|未安装|不合法|缺少|defaulting")),
]

# 探针名→链名（一行一探针）：CONFIRMED 正向判定/clean 死链判定通用入账，
# 不再逐名硬编码——attack.py 工具面 57 个，黑板此前只认 3 个是联动断层（计划926 一）
_PROBE2CHAIN = {
    "sqli_probe": "sqli", "nosql_probe": "sqli", "graphql_probe": "sqli",
    "cmdi_probe": "rce", "lfi_probe": "lfi", "upload_bypass": "upload",
    "path_bypass": "trav", "ssrf_probe": "ssrf", "xxe_probe": "xxe", "ssti_probe": "ssti",
    "jwt_attack": "auth", "pass_spray": "auth", "unauth_scan": "auth",
    "privesc_scan": "privesc",
}

# 接力打法表（plan 分族提示，一行一族；序列化族 + 链域，计划926 一对称性补齐）
_PLAY = {
    "shiro": "rememberMe 打 ysoserial（默认 key kPH+bIxk5D2deZiIxcaaaA== 或爆破，1024 位 BC 天然支持）",
    "java_deser": "序列化流实锤 → ObjectInputStream 入口找 sink（rev_tool dec_jar --sarif 定位），CC6/CC2 链按 commons-collections 版本选",
    "fastjson": "fastjson autoType → JNDI 注入（ldap:// 指到 oob 信箱验回连），1.2.24/1.2.47 两条通杀 payload",
    "weblogic_t3": "T3 协议反序列化 → CVE-2015-4852/CVE-2020-2883 链，先 oob 验类加载",
    "jboss": "JMXInvokerServlet 直接 POST 序列化流（ysoserial CC 链）",
    "struts_ognl": "OGNL 注入 → S2-045（Content-Type 头）/S2-057 双探针",
    "rce": "命令注入实锤 → RCE 端点当 webshell 用（先 id/whoami 定权），rev_shell 接交互",
    "lfi": "LFI 实锤 → php://filter 读源码收密钥，日志包含/会话文件包含升 RCE",
    "upload": "上传已通 → 传变形 php 马，拼接路径直连 webshell 验证执行",
    "trav": "穿越命中 → 直读 etc/passwd 与源码备份收密钥，喂登录链",
    "ssrf": "SSRF 已见 → oob 信箱验回连后打内网（gopher 打 redis 写马是终局）",
    "xxe": "XXE 已见 → OOB 外带 + php://filter 读文件收密钥",
    "ssti": "SSTI 已见 → {{7*7}} 档位确认后直接上 RCE payload",
    "auth": "认证面已破 → 凭据喂横向（同密复用扫全资产面）",
    "privesc": "提权面已见 → sudo -l/SUID/内核三件排查（GTFOBins 对表）",
}

# 链名→RAG 查询词（六·3 链态推：跃迁时 rag_push watcher 按此检索落 run/rag_push/<链>.txt，
# 黑板 tick 附加进快照；watcher 没跟上就给查询令行让模型自己 search_docs——两边都通）
_RAG_Q = {
    "shiro": "shiro rememberMe ysoserial default key detect exploit",
    "java_deser": "java deserialization commons-collections gadget chain exploit",
    "fastjson": "fastjson autoType JNDI exploit version check",
    "weblogic_t3": "weblogic T3 protocol deserialization CVE exploit",
    "jboss": "jboss JMXInvokerServlet deserialization exploit",
    "struts_ognl": "struts2 OGNL injection S2-045 S2-057 exploit",
    "rce": "command injection bypass WAF IFS encoding webshell",
    "lfi": "LFI php filter log poisoning session file RCE",
    "upload": "upload bypass extension content-type webshell connect",
    "trav": "path traversal dotdot read backup file credentials",
    "ssrf": "SSRF gopher redis intranet pivot cloud metadata",
    "xxe": "XXE OOB exfiltrate php filter file read",
    "ssti": "SSTI jinja twig freemarker detect RCE payload ladder",
    "sqli": "SQL injection union boolean time-based second-order",
    "auth": "credential reuse password spray lateral movement",
    "privesc": "linux privesc sudo SUID kernel exploit GTFOBins",
}


class Blackboard:
    def __init__(self):
        self.assets = {}   # path/URL(≤80) -> {m: 方法/工具, note: 版本/特征, r: 首见轮}
        self.creds = []    # [kind, value, round]
        self.privs = {}    # kind -> value（uid=33(www-data) / role=admin）
        self.vulns = {}    # "vtype@ep" -> round（submit_vuln ACCEPTED 入账）
        self.chain = {}    # 链名 -> [state, desc, round]（五态机）
        self.last_sent = 0     # 上次快照注入轮
        self.dirty = False     # 状态跃迁（新 vuln/新凭据/新权限/链态跃迁）→ 立即拍
        self.fails = 0         # 连续工具失败计数（ERROR: 前缀），≥3 = 通道问题非靶问题
        self.errs = {}         # 失败分型累计桶（net/usage/other；成功不清零，诊断量）
        # 六·1 采纳率遥测：tips 注入记 pend，下轮 observe 工具名命中即 hit（一 pend 一结）
        self.pend = []         # 待结算建议（注入快照时的 tips 文本）
        self.tips_sent = 0
        self.tips_hit = 0
        # 六·2 假阳性复核：CONFIRMED 记首探针源，异探针/专机定级再中才 verified
        self.src = {}          # 链名 -> 首判据探针名
        self.verified = set()  # 双判据链（可信 dump）
        # 六·3 链态推 RAG：跃迁令队列（消费制，snapshot 附加后出队；不随档——旧知识已在上轮快照）
        self.trig = []
        self.round = 0

    def _chain_set(self, k, state, desc):
        old = self.chain.get(k)
        # 单调跃迁：只升不降（dead 终态除外——seen 期可标 dead，exploited 后不降）
        if old and _ST_RANK.get(old[0], 0) >= _ST_RANK[state]:
            return
        self.chain[k] = [state, desc, self.round]
        self.dirty = True
        if k in _RAG_Q:  # 六·3：跃迁进 RAG 推送队列（消费制，snapshot 附加后出队）
            self.trig.append(k)

    # ---------- 观察：run_tool 后每调用一次 ----------
    def observe(self, rnd, name, args, out):
        self.round = rnd
        # 六·1 采纳率结算：注入后首轮工具调用即结（一 pend 一结，命中与否都清）
        if self.pend:
            self.tips_hit += sum(name in t for t in self.pend)
            self.pend = []
        out = out if isinstance(out, str) else str(out)
        # 资产：http/browser 打过的端点（首见记，≤60 条防膨胀）
        if name in ("http", "browser") and len(self.assets) < 60:
            p = args.get("path") or args.get("url") or ""
            if p:
                p = str(p)[:80]
                a = self.assets.setdefault(p, {"m": str(args.get("method") or name), "note": "", "r": rnd})
                if args.get("body") and not a["note"]:
                    a["m"] = (args.get("method") or "GET").upper()
        # 凭据/权限/链特征：全长扫描（命中按条截，creds 去重限 12）
        for kind, rx, in _CREDS_RE:
            for m in list(rx.finditer(out))[:8]:
                v = (m.group(1) if m.lastindex else m.group(0))[:80]
                if v.lower() in ("delete", "null", "undefined", "true", "false"):
                    continue
                if not any(c[1] == v for c in self.creds):
                    self.creds.append([kind, v, rnd])
                    if kind in ("jwt", "pass"):
                        self.dirty = True
        for kind, rx in _PRIV_RE:
            m = rx.search(out)
            if m:
                v = m.group(0)[:60]
                if self.privs.get(kind) != v:
                    self.privs[kind] = v
                    self.dirty = True
        for kind, rx in _SER_RE:
            if rx.search(out):
                self._chain_set(kind, SEEN, "序列化特征已见")
        for kind, rx in _CHAIN_RE:
            if rx.search(out):
                self._chain_set(kind, SEEN, "链特征已见")
        # 漏洞入账：submit_vuln ACCEPTED / 旗入账
        if name == "submit_vuln" and _ACCEPT_RE.search(out):
            ep = str(args.get("endpoint") or args.get("path") or "?")[:60]
            k = f"{args.get('vuln_type') or 'vuln'!s}@{ep}"
            if k not in self.vulns:
                self.vulns[k] = rnd
                self.dirty = True
        # 链进度：探针族通用入账（CONFIRMED→实锤 / clean→死链，一行映射表并掉逐名硬编码）
        if name in _PROBE2CHAIN:
            ck = _PROBE2CHAIN[name]
            if _CONFIRM_RE.search(out):
                self._chain_set(ck, CONFIRMED, f"@{str(args.get('path') or args.get('url') or '?')[:60]}")
                # 六·2 假阳性复核：异探针再 CONFIRMED = 双判据 verified（首源 setdefault）
                if ck in self.src:
                    if self.src[ck] != name:
                        self.verified.add(ck)
                else:
                    self.src[ck] = name
            elif _SQLI_CLEAN_RE.search(out) and ck not in self.chain:  # 未确认过才标死，防误杀已实锤链
                self._chain_set(ck, DEAD, f"@{str(args.get('path') or '?')[:60]}")
        if name == "sqli_auto" and re.search(r"(?i)dump|rows?\b|✓", out[:600]):
            self._chain_set("sqli", EXPLOITED, "dumped")
        if name in ("rev_shell",) and re.search(r"(?i)connected|session established", out[:400]):
            self._chain_set("shell", EXPLOITED, "接通")
        # 失败信号：attack.py run_tool 失败统一 ERROR: 前缀——连续 3 次即通道问题非靶问题（计划926 一·3）
        if out.startswith("ERROR:"):
            kind = next((k for k, rx in _ERR_KIND if rx.search(out)), "other")
            self.errs[kind] = self.errs.get(kind, 0) + 1
            self.fails += 1
        elif self.fails:
            self.fails = 0
        # 通用战果识别：任何工具输出带条 32 定级前缀（sqlstrik/rev_tool 手跑战果也入账）
        if "·CWE-89]" in out:
            if "dump" in out.lower() or "tables＝" in out or "·CWE-200]" in out:
                self._chain_set("sqli", EXPLOITED, "dumped(专机)")
            elif "UNION" in out or "注入" in out:
                self._chain_set("sqli", CONFIRMED, "CWE-89 定级命中")
                self.verified.add("sqli")  # 专机 UNION 回显=强二判据（六·2）
        if _FLAG_RE.search(out) and name != "http":
            self._chain_set("chain", POST, "旗已入账")  # 旗本体走 attack.py flags 集合，黑板只记链态
            for k in self.chain:  # 旗到＝主链 post
                if self.chain[k][0] == EXPLOITED:
                    self._chain_set(k, POST, "闭环")

    # ---------- 规划器：状态 → 下一步建议（有序规则表，首中即返，dead 链不再建议） ----------
    def plan(self):
        tips = []
        st = lambda k, s=None: k in self.chain and (s is None or self.chain[k][0] == s)
        has = lambda k: any(k in c[1].lower() or c[0] == k for c in self.creds)
        # 通道故障置顶：连续 ERROR 是出口/靶问题，继续打工具全白费（计划926 一·3）；
        # 分型主桶定处置方向——net 换出口可救，usage 是参数错换出口无用（0926 补3）
        if self.fails >= 3:
            top = max(self.errs, key=self.errs.get, default="")
            hint = {"net": "（主桶 net → 通道/代理死，proxy rotate 换出口）",
                    "usage": "（主桶 usage → 工具用法/参数错，查参数非通道）"}.get(top, "")
            tips.append(f"连续 {self.fails} 次工具 ERROR{hint}，仍败查靶存活")
        if self.privs.get("root"):
            tips.append("root 已到手 → 直奔收旗：find / -name 'flag*' / env / history 三连")
        if st("sqli", CONFIRMED):
            if "sqli" not in self.verified:  # 六·2：单判据先复核，防假阳性白费 dump 轮
                tips.append("sqli 单判据 CONFIRMED → 先异向量复核（换判据探针再跑一遍或换参数点重放）过再 dump")
            else:
                tips.append("sqli 已 CONFIRMED 未 dump → sqli_auto dump=<db>.* 一发捞数据（别手拼 UNION）")
        if st("sqli", EXPLOITED) and not st("sqli", POST):
            tips.append("sqli 已 dump → 表内凭据字段喂登录链，admin@users 优先重登")
        # RCE 催 shell 泛化：链态 CONFIRMED 或 vulns ACCEPTED 任一路入账即催（计划926 一·2）
        if (st("rce", CONFIRMED) or any("rce" in k.lower() for k in self.vulns)) and not st("shell"):
            tips.append("RCE 已实锤未接 shell → rev_shell start 拿交互（或 RCE 端点当 webshell 轮询）")
        if st("shell", EXPLOITED) and not st("shell", POST):
            tips.append("shell 已接通 → 后渗透三件：whoami/id 定权限、history/配置文件收凭据、翻 flag")
        # 打法表族循环合一（序列化 6 + 链域 9 一张表，seen/confirmed 未 exploited 都催，首中即止）
        for k, play in _PLAY.items():
            if st(k, SEEN) or st(k, CONFIRMED):
                tips.append(f"{k} 特征已见 → {play}")
                break
        if has("jwt"):
            tips.append("手上有 JWT → jwt_attack 三连（alg none / 弱密爆破 / kid 注入），破了喂 admin 链")
        admin_ep = next((p for p in self.assets if _ADMIN_PATH_RE.search(p)), None)
        if admin_ep and not any(k.startswith(("auth", "pass")) for k in self.vulns):
            tips.append(f"后台面 {admin_ep[:40]} → chain auth 登录爆破，pass_spray 常用口令补刀")
        dead = [k for k, v in self.chain.items() if v[0] == DEAD]
        if dead and not self.vulns and self.round > 8:
            tips.append(f"死链 {','.join(dead[:3])} → 换根资产（资产表挑交互面）重新铺")
        if has("cookie") or self.creds:
            tips.append("手上有凭据/会话 → 先验登录态有效期（老 cookie 直发一次），失效走 chain auth 重登")
        if not self.assets:
            tips.append("资产表空 → dirb list=cn 先铺面（.cn 系靶必中）")
        elif not self.vulns and not self.chain and self.round > 6:
            tips.append("打了多轮零入账 → 从资产表挑交互面 param_probe 探隐藏参数后逐点 sqli_probe")
        return tips[:3]

    # ---------- 快照 ----------
    def snapshot(self):
        a = " ".join(list(self.assets)[-6:]) or "无"
        c = " ".join(f"{k}:{v[:24]}" for k, v, _ in self.creds[-4:]) or "无"
        v = " ".join(self.vulns) or "无"
        p = " ".join(f"{k}={x[:30]}" for k, x in self.privs.items()) or "未拿下执行位"
        ch = " | ".join(f"{k}:{_ST_SHORT[s[0]]}{s[1][:30]}" for k, s in list(self.chain.items())[-6:]) or "无"
        tips = self.plan()
        t = ("；".join(tips)) if tips else "保持现路线"
        self.pend = list(tips)  # 六·1：注入即记 pend（attack.py 只经 tick 调 snapshot）
        self.tips_sent += len(tips)
        # 六·3：RAG 推送消费——队尾链优先，watcher 已落卡附知识，未落给查询令（链留队再试）
        rag = ""
        if self.trig:
            k = self.trig[-1]
            fp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "run", "rag_push", f"{k}.txt")
            if os.path.exists(fp):
                self.trig.pop()
                with open(fp, encoding="utf-8") as f:
                    rag = f"[{k} 打法卡] {f.read()[:300]}"
            else:
                rag = f"[{k} 跃迁] RAG 令: {_RAG_Q[k]}（search_docs 取打法）"
                self.trig = self.trig[-3:]
        tm = f"遥测: 建议采纳 {self.tips_hit}/{self.tips_sent}" if self.tips_sent else ""
        s = (f"[blackboard r{self.round}] 资产(近): {a}\n凭据: {c}\n实锤: {v}\n"
             f"权限: {p}\n链进度: {ch}\n下一步建议: {t}")
        return s + (f"\n{rag}" if rag else "") + (f"\n{tm}" if tm else "")

    # ---------- tick：轮末调用，返回注入文本或 None ----------
    def tick(self, rnd):
        if rnd - self.last_sent >= 10 or (self.dirty and rnd - self.last_sent >= 3):
            self.last_sent = rnd
            self.dirty = False
            return self.snapshot()
        return None

    # ---------- 随档 ----------
    def dump(self):
        return {"assets": self.assets, "creds": self.creds, "privs": self.privs,
                "vulns": self.vulns, "chain": self.chain, "fails": self.fails, "errs": self.errs,
                "tips_sent": self.tips_sent, "tips_hit": self.tips_hit,
                "src": self.src, "verified": sorted(self.verified),
                "last_sent": self.last_sent, "round": self.round}

    def load(self, d):
        self.assets = dict(list((d.get("assets") or {}).items())[-60:])
        self.creds = [c for c in (d.get("creds") or []) if isinstance(c, list) and len(c) == 3][-12:]
        self.privs = {k: v for k, v in (d.get("privs") or {}).items() if isinstance(k, str)}
        self.vulns = {k: v for k, v in (d.get("vulns") or {}).items() if isinstance(k, str)}
        self.chain = {k: v for k, v in (d.get("chain") or {}).items()
                      if isinstance(k, str) and isinstance(v, list) and len(v) == 3}
        self.last_sent = d.get("last_sent") or 0
        self.round = d.get("round") or 0
        self.fails = int(d.get("fails") or 0)
        self.errs = {k: int(v) for k, v in (d.get("errs") or {}).items()}
        self.tips_sent = int(d.get("tips_sent") or 0)
        self.tips_hit = int(d.get("tips_hit") or 0)
        self.src = {k: v for k, v in (d.get("src") or {}).items() if isinstance(k, str)}
        self.verified = {k for k in (d.get("verified") or []) if isinstance(k, str)}
        # resume 补队：trig 不随档（同进程内旧知识已注入过），但断点重续是新进程——
        # 已 CONFIRMED+ 链正卡在 exploitation，打法卡不能因断点断供（一次性补队，消费制自然出队）
        self.trig = [k for k, v in self.chain.items()
                     if k in _RAG_Q and _ST_RANK.get(v[0], 0) >= 1][:3]


_ST_SHORT = {SEEN: "▸", CONFIRMED: "✓", EXPLOITED: "◆", POST: "★", DEAD: "✗"}


if __name__ == "__main__":
    # 冒烟：观察→跃迁→tick 注入→随档回环 + 族扩/五态/死链/专机联动
    bb = Blackboard()
    bb.observe(1, "http", {"path": "/api/login", "method": "POST", "body": "u=a"},
               'HTTP 200\nSet-Cookie: PHPSESSID=abc123def456; path=/\n{"token":"eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1IjoxfQ.sigsig"}}')
    bb.observe(3, "sqli_probe", {"path": "/item"}, "CONFIRMED boolean-based (MySQL)")
    bb.observe(4, "nosql_probe", {"path": "/item"}, "CONFIRMED boolean-based")  # 异探针复核 → verified
    bb.observe(5, "submit_vuln", {"vuln_type": "sqli", "endpoint": "/item"}, "[ACCEPTED] 入账")
    bb.observe(7, "http", {"path": "/api/whoami"}, "uid=33(www-data)")
    s = bb.tick(11)
    assert s and "sqli@/item" in s and "uid=33" in s and "sqli_auto dump" in s, s
    bb.trig = []  # trig 不随档（六·3 设计），回环对齐后再比
    d = bb.dump(); bb2 = Blackboard(); bb2.load(d)
    # resume 补队：已 CONFIRMED+ 链在断点重续后重新进队（打法卡不因断点断供）
    assert "sqli" in bb2.trig and len(bb2.trig) <= 3, bb2.trig
    bb2.trig = []
    assert bb2.snapshot() == bb.snapshot()
    bb.observe(20, "http", {"path": "/x"}, "Set-Cookie: rememberMe=deleteMe;")
    assert "shiro" in bb.chain and bb.chain["shiro"][0] == SEEN
    bb.observe(21, "http", {"path": "/y"}, '{"@type":"com.sun.rowset.JdbcRowSetImpl"}')
    assert "fastjson" in bb.chain
    assert any("shiro" in t and "ysoserial" in t for t in bb.plan())  # 族循环首中即止
    bb._chain_set("shiro", EXPLOITED, "smoke")  # 已利用族不再催 → fastjson 接棒
    assert any("fastjson" in t and "JNDI" in t for t in bb.plan())
    bb.observe(22, "sqli_auto", {"dump": "db.users"}, "dump 14 rows OK")
    assert bb.chain["sqli"][0] == EXPLOITED
    # 专机联动：sqlstrik 定级前缀战果（bb 已 EXPLOITED → 同 rank 单调不重写 desc）
    bb.observe(23, "shell_cmd", {}, "[Critical·CWE-89] UNION 注入：3 列\n[High·CWE-200] tables＝users")
    assert bb.chain["sqli"][0] == EXPLOITED and bb.chain["sqli"][1] == "dumped"
    # 死链：另一点探针明判无洞（已实锤链不降级）
    bb.observe(24, "sqli_probe", {"path": "/safe"}, "NOT confirmed - clean")
    assert bb.chain["sqli"][0] == EXPLOITED
    bb3 = Blackboard()
    bb3.observe(1, "sqli_probe", {"path": "/a"}, "NOT confirmed")
    bb3.observe(2, "sqli_probe", {"path": "/a"}, "NOT confirmed - clean")
    assert bb3.chain["sqli"][0] == DEAD
    # 单调性：seen 期标死后 confirmed 仍可进（rank 0 < 1）
    bb3.observe(3, "sqli_probe", {"path": "/a"}, "CONFIRMED time-based")
    assert bb3.chain["sqli"][0] == CONFIRMED
    # 专机战果直升：CONFIRMED → CWE-89 定级前缀 → EXPLOITED
    bb3.observe(4, "shell_cmd", {}, "[Critical·CWE-89] UNION 注入：3 列\n[High·CWE-200] tables＝users")
    assert bb3.chain["sqli"][0] == EXPLOITED and "专机" in bb3.chain["sqli"][1]
    # SSTI 探针回显 + 旗闭环
    bb.observe(25, "http", {"path": "/tpl"}, "{{7*7}}=49")
    assert "ssti" in bb.chain
    bb.observe(26, "shell_cmd", {}, "flag{w0n_32_7}")
    assert any(v[0] == POST for v in bb.chain.values())
    s2 = bb.tick(27)  # r25 跃迁置 dirty + 距上次注入 16 轮 → 应拍
    assert s2 and "shiro" in s2, s2
    bb.observe(28, "http", {"path": "/z"}, "HTTP 200 ok")
    assert bb.tick(29) is None  # 无跃迁且距上次注入仅 2 轮 → 不拍
    # 计划926 一：探针映射泛化（cmdi→rce / lfi 死链）+ jwt/admin 推理 + 失败信号
    bb4 = Blackboard()
    bb4.observe(1, "cmdi_probe", {"path": "/ping"}, "CONFIRMED blind command injection")
    assert bb4.chain["rce"][0] == CONFIRMED
    assert any("rev_shell" in t for t in bb4.plan())  # RCE 链态催 shell（不再只认 vulns）
    bb4.observe(2, "lfi_probe", {"path": "/b"}, "NOT confirmed - clean")
    assert bb4.chain["lfi"][0] == DEAD
    bb4.observe(3, "http", {"path": "/x"}, "Bearer eyJhbGciOiJIUzI1NiJ9.eyJhIjoxfQ.sig123456789")
    assert any("jwt_attack" in t for t in bb4.plan())
    bb6 = Blackboard()
    bb6.observe(1, "http", {"path": "/manager/html"}, "HTTP 401")
    assert any("后台面" in t for t in bb6.plan())
    bb5 = Blackboard()
    for i in range(3):
        bb5.observe(i + 1, "http", {"path": "/x"}, "ERROR: proxy timeout")
    assert bb5.fails == 3 and "换出口" in bb5.plan()[0]  # net 主桶 → 换出口提示
    bb5.observe(4, "http", {"path": "/x"}, "ERROR: POST/PUT missing path param")
    assert bb5.errs == {"net": 3, "usage": 1}
    bb5.observe(5, "http", {"path": "/x"}, "HTTP 200")
    assert bb5.fails == 0 and sum(bb5.errs.values()) == 4  # 连续计数清零，分型桶保留
    bb8 = Blackboard()
    for i in range(3):
        bb8.observe(i + 1, "http", {"path": "/x"}, "ERROR: POST/PUT missing path param")
    assert "查参数" in bb8.plan()[0]  # usage 主桶 → 提示查参数非换出口
    # 0926 补1：_CHAIN_RE 链域 6 正则全覆盖入账（ssrf/xxe/ssti/upload/trav/lfi 各一实锤样例）
    bb7 = Blackboard()
    bb7.observe(1, "oob", {"domain": "x.oast.me"}, "OOB callback received from 172.17.0.2")
    bb7.observe(2, "http", {"path": "/p"}, "XXE confirmed via SYSTEM entity leak")
    bb7.observe(3, "http", {"path": "/t"}, "{{7*7}}=49 reflected in title")
    bb7.observe(4, "upload_bypass", {"path": "/u"}, "shell.php uploaded → /uploads/shell.php")
    bb7.observe(5, "http", {"path": "/d"}, "read ../../../../etc/passwd via traversal")
    bb7.observe(6, "lfi_probe", {"path": "/f"}, "lfi: /etc/passwd contents returned")
    for ck in ("ssrf", "xxe", "ssti", "upload", "trav", "lfi"):
        assert bb7.chain[ck][0] in (SEEN, CONFIRMED), ck
    assert any("php://filter" in t for t in bb7.plan())  # 族循环首中 lfi（_PLAY 序 lfi 先于 ssrf）→ 接力打法进 plan
    # 六·1 遥测 + 六·2 复核 + 六·3 RAG 推（计划926 六全三改）
    bb9 = Blackboard()
    bb9.observe(1, "sqli_probe", {"path": "/q"}, "CONFIRMED boolean-based (MySQL)")
    assert "异向量复核" in bb9.plan()[0]  # 单判据 → 复核提示置顶
    bb9.observe(2, "nosql_probe", {"path": "/q"}, "CONFIRMED boolean-based")  # 异探针再中
    assert "sqli" in bb9.verified and bb9.src["sqli"] == "sqli_probe"
    assert any("sqli_auto" in t for t in bb9.plan())  # verified → dump 建议回归
    s9 = bb9.tick(3)  # dirty 且距上次≥3 → 拍（记 pend + trig 查询令）
    assert "建议采纳 0/2" in s9 and "RAG 令" in s9, s9
    bb9.observe(4, "sqli_auto", {"dump": "x"}, "dump 3 rows")  # 工具名命中 pend（sqli_auto 在 tip）
    assert bb9.tips_hit == 1 and bb9.pend == []  # 一 pend 一结
    pp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "run", "rag_push", "sqli.txt")
    os.makedirs(os.path.dirname(pp), exist_ok=True)
    with open(pp, "w", encoding="utf-8") as f:
        f.write("union select 1,2,3-- 探列数；information_schema 收表名")
    bb9.observe(5, "http", {"path": "/z"}, "HTTP 200")
    s10 = bb9.tick(13)  # watcher 已落卡 → 附打法卡并消费
    assert "打法卡" in s10 and "union select" in s10, s10
    os.remove(pp)  # 清理冒烟产物
    d9 = bb9.dump(); bb9x = Blackboard(); bb9x.load(d9)
    assert bb9x.verified == {"sqli"} and bb9x.tips_hit == 1  # 遥测/复核随档回环
    # 快照预算
    assert len(bb.snapshot()) <= 700, len(bb.snapshot())
    print("blackboard smoke OK:", len(bb.snapshot()), "chars,",
          len(bb.chain), "chains")
