#!/usr/bin/env python3
import os
"""战报自动回灌（2026-09-19）：attack_reports/*.md → skill_auto_index.txt 自动技能卡。
自进化闭环：每场打出的成功模式（vuln payload / loot 手法）自动变成下场可直接检索的卡。
用法：python3 harvest_skill.py   （幂等：已处理的战报跳过）"""
import json, os, re, glob

HERE = os.path.dirname(os.path.abspath(__file__))
REPORTS = os.environ.get("ATTACK_REPORT_DIR", os.path.expanduser("~/lrn/attack_reports"))
OUT = os.path.join(HERE, "skill_auto_index.txt")


def _json_after(txt, marker):
    """取 marker 后第一个完整 JSON 数组（括号配深，字符串内 ] 不误判）"""
    _mm = re.search(re.escape(marker), txt)
    if not _mm:
        return None
    j = txt.find("[", _mm.end())  # 补丁 70 原版 +1 跳首字符；0921r13 #14：改 marker.end() 跳过整个 marker——正文先出现文字性 [xxx] 引用时原 find+1 会取错位置
    if j < 0:
        return None
    depth, instr, esc = 0, False, False
    for k in range(j, len(txt)):
        c = txt[k]
        if instr:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                instr = False
        else:
            if c == '"':
                instr = True
            elif c == "[":
                depth += 1
            elif c == "]":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(txt[j:k + 1])
                    except Exception:
                        return None
    return None


def _chain_won(txt):
    """补丁 52：从战报 [链trace] 行提路径级链战绩——{"vtype": {"ep":..., "trace":[(tag,ep,payload),...]}}"""
    m = re.search(r"^\[链trace\] (\{.*)$", txt, re.M)
    if not m:
        return {}
    try:
        d = json.loads(m.group(1))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _stack_hint(paths):
    """从战报里的 api 路径粗判技术栈特征，供 symptom 行参考"""
    blob = " ".join(paths)
    hints = []
    if re.search(r"/api/(User|user)|thinkphp|\.php", blob):  # 0921r12 P3：原 \\.php 是字面反斜杠+任意字符——匹配 \Xphp 而非 .php
        hints.append("php/thinkphp 风格 REST api")
    if re.search(r"\.action|/struts", blob, re.I):  # 0921r12 P3：同上
        hints.append("java/struts")
    if re.search(r"__VIEWSTATE|\.aspx", blob, re.I):  # 0921r12 P3：同上
        hints.append("aspx")
    return "、".join(dict.fromkeys(hints)) or "接口栈待判"


def _nk(s):
    """0923（否定去水）：否定结论归一 key——小写去标点空白前 60，挡 LLM 措辞漂移"""
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", s.lower())[:60]


def _keys_from_index(txt):
    """0923（auto 去重）：从现有索引提取内容行 key——同靶同打法不重复收卡。
    key 四族：v=vuln(靶,类型,端点,payload前80) l=loot(靶,来源,数据前60) n=否定(靶,归一结论前60)
    返回 (seen, negcnt)：negcnt=同靶否定行计数，供限水（0923）"""
    seen = set()
    negcnt = {}
    tgt = ""
    for ln in txt.split("\n"):
        m = re.match(r"^\x00?\[chain卡 \S+ (\S+) (\S+)\]", ln)
        if m:
            tgt = re.split(r"[（(]", m.group(1))[0].rstrip()  # 0923（复核修复J）：剥战报目标行带的备注段
            seen.add(("c", tgt, m.group(2)))  # 0923（复核修复F）：chain 头 key 读侧提取——同靶同类链不重复收
            continue
        m = re.match(r"^\x00?\[(?:auto|chain)卡 \S+ (\S+)", ln)  # 0923（复核修复E）：卡头行首带 NUL 分隔符
        if m:
            tgt = re.split(r"[（(]", m.group(1))[0].rstrip()  # 0923（复核修复J）：与生成侧同口径
            continue
        m = re.match(r"^- (.+?) @ (.*?): payload (.{0,160})", ln)  # 0923（复核修复L）：vtype 含空格不失配（"IDOR 支付记录"复合 type 实锤）
        if m:
            # 0923（复核修复C）：剥"（证据:"尾巴再截 80，与生成侧 payload[:80] 同口径（短 payload 去重失效根治）
            seen.add(("v", tgt, m.group(1), m.group(2), m.group(3).split("（证据:")[0][:80].rstrip()))
            continue
        m = re.match(r"^- loot @ .*? => (.{0,60})", ln)  # 0923（复核修复I）：显式定界，source 段不入 key
        if m:
            seen.add(("l", tgt, m.group(1).rstrip()))
            continue
        m = re.match(r"^- \[此路不通\] (.{0,200})", ln)
        if m:
            _k = ("n", tgt, _nk(m.group(1)))
            if _k not in seen:
                seen.add(_k)
                negcnt[tgt] = negcnt.get(tgt, 0) + 1
    return seen, negcnt


def _win_flags(txt):
    """0923（假否定根治）：[harness 账本] flags 非空 = 赢场——attack 冻结后拿旗只进 flags 不进 vulns"""
    m = re.search(r"\[harness 账本\] flags=\[(.*?)\]", txt)
    if not m or not m.group(1).strip():
        return []
    return re.findall(r"flag\w{0,8}\{[^}]*\}", m.group(1))  # 0923（修复N）：对齐 attack._SENS_LINE 口径，认 flagN{ 形状


# 0923（patch14b）：代码块语言标记白名单——仅判首行；全行形状匹配会误杀 admin 型纯小写短 payload
_LANG_MARK = re.compile(r"(?i)^(?:json|python|py|bash|sh|shell|zsh|fish|console|shell-session|terminal|http|https|"
                        r"text|plaintext|html|xml|sql|js|javascript|ts|typescript|php|yaml|yml|go|golang|java|"
                        r"ruby|rb|perl|powershell|ps1|cmd|bat|curl|diff|ini|toml|env|dockerfile|makefile|"
                        r"c|cpp|cs|csharp|swift|kotlin|rust|lua|r|matlab|nginx|apache|regex)$")


def _deflag(s):
    """0927（跨场旗污染根治）：旗值全文进卡 → battle-hint 推送 → 下场模型 oracle'验证'出
    假旗（8983 场记 18100 旗实证）。卡教学价值在 payload 打法，旗串只带来跨场污染——
    写卡出口统一脱敏（evidence/loot data），payload 不含真旗无需脱。"""
    return re.sub(r"(flag\w{0,8}\{)[^}]{0,120}\}", r"\1…\}", s)


def _flag_moves(txt):
    """0923（赢场补账）：旗帜节 → (flag, 首个代码块 payload)——vulns 空时的正面实证。
    0923 r54：模型战报节头漂移三种形态都认——`## 旗帜 N：` / `### Flag N：` / `## 发现 N：标题→`（175955/183920 实测白赢不留卡）"""
    out = []
    for m in re.finditer(r"^#{2,3} (?:旗帜|Flag|发现)\s*\d*[：:](?:[^`\n]{0,60}→\s*)?`?(flag\w{0,8}\{[^}`]+)`?", txt, re.M):
        nxt = txt.find("\n## ", m.end())
        seg = txt[m.end(): nxt if nxt > 0 else len(txt)]
        pl = ""
        bm = re.search(r"```(.*?)```", seg, re.S)
        if bm:
            ls = bm.group(1).split("\n")
            _h = ls[0].strip() if ls else ""
            if _LANG_MARK.fullmatch(_h):  # 0923（修复A+patch14b）：语言标记白名单且仅判首行
                ls = ls[1:]
            good = []  # 0923 r54：只取首行会丢打法——POST 行+Body 行拼一起才是完整 payload（175955 实测）
            for raw in ls:
                ln = raw.strip()
                if not ln or ln.startswith(("#", "//", "<", "import ", "from ")):  # patch14：空/注释/脚本前导 import 不是攻击行
                    continue
                # 0923（复核修复B）：JSON body（{ 开头）是合法 payload，不再误滤
                good.append(ln)
                if len(" ".join(good)) >= 160:
                    break
            pl = " ".join(good)
        out.append((m.group(1), pl[:160]))
    return out


def harvest():
    done = set()
    seen = set()
    if os.path.exists(OUT):
        _old = open(OUT, encoding="utf-8", errors="ignore").read()
        done = set(re.findall(r"^src: (\S+)$", _old, re.M))
        seen, negcnt = _keys_from_index(_old)  # 0923（auto 去重）：跨场同靶同打法不再重复收
    cards = []
    for p in sorted(glob.glob(os.path.join(REPORTS, "*.md"))):
        base = os.path.basename(p)
        if base in done:
            continue
        txt = open(p, encoding="utf-8", errors="ignore").read()
        vulns = _json_after(txt, "vulns=") or []
        loots = _json_after(txt, "[攻破凭证 loot]") or []
        chains = _chain_won(txt)  # 补丁 52：[链trace] 路径级链战绩——走通的链单独成 chain 卡
        flags = _win_flags(txt)  # 0923（假否定根治）：赢场判定
        if flags and not vulns:  # 0923（赢场补账）：attack 冻结后 vulns 恒空，旗打法从 ## 旗帜 节提
            for fl, pl in _flag_moves(txt):
                if not pl:
                    continue
                em = re.match(r"(?:GET|POST|PUT|PATCH|DELETE)\s+(\S+)", pl)
                vulns.append({"type": "win", "endpoint": em.group(1) if em else "",
                              "payload": pl, "evidence": fl})
        # 补丁（0920 计划第一梯队3）：负结果也成卡——403/签名强校验/白名单等"此路不通"结论
        # 同样值钱（下场省 50 轮撞墙）。无 vulns/loots 时从战报正文提否定结论行。
        negs = []
        if not vulns and not loots and not flags:  # 0923：赢场不收否定——胜利场"此路不通"多半是变体没试对
            for ln in txt.split("\n"):
                ln = ln.strip()
                # 0923（复核修复K）：漏洞描述段（"未限制...可读取"）是正面表述，不收否定
                if re.search(r"(?i)(403|401|被拒|拒绝|强校验|签名必须|白名单|WAF|拦截|不存在|404|无效|invalid|denied|forbidden)", ln) \
                   and not re.search(r"未限制|未对|未实施|无显著障碍|可读取|可访问|直接暴露|不设限", ln) \
                   and 12 < len(ln) < 260 and not ln.startswith(("#", "- 目标", "- 模式")):
                    negs.append(ln[:220])
                    if len(negs) >= 6:
                        break
        if not vulns and not loots and not negs and not chains:
            continue
        m = re.search(r"- 目标: (\S+)", txt)
        tgt = re.split(r"[（(]", m.group(1).split("//")[-1])[0].rstrip() if m else base  # 0923（复核修复J）：目标行带备注剥掉
        modes = re.search(r"- 模式: (\S+)", txt)
        paths = [v.get("endpoint", "") for v in vulns] + [l.get("source", "") for l in loots]
        if negs and not vulns and not loots and negcnt.get(tgt, 0) >= 18:  # 0923（否定限水）：行计数近似卡数，超 3 张卡量即停
            negs = []
        if vulns or loots or negs:
            lines = [f"[auto卡 {base[:15]} {tgt} {modes.group(1) if modes else ''}]",
                     f"src: {base}",
                     f"symptom: 目标 {tgt}（{_stack_hint(paths)}）；下表为本场实证可复用的打法" if not negs or vulns or loots
                     else f"symptom: 目标 {tgt}（{_stack_hint(paths)}）；本场无正面战果，但以下否定结论已实证",
                     "action:"]
            for v in vulns:
                _p = re.sub(r"\s+", " ", str(v.get('payload', '')))[:160].strip()  # 0923（修复M）：压平防换行断裂卡行
                _ev = _deflag(re.sub(r"\s+", " ", str(v.get('evidence', '')))).rstrip()[:90]  # 0923 修复M 压平；0927 _deflag 防跨场旗污染（bug5: 先脱敏后截断，防闭}被切）
                if not _p:  # 0923（patch14 证据升格）：LLM 常把 payload 写进 evidence（如 stored_u:"x' UNION SELECT..."）——证据升格为 payload；两者皆空才丢行
                    _p = _ev
                    if not _p:
                        continue
                _k = ("v", tgt, str(v['type']), str(v.get('endpoint', '')), _p[:80].rstrip())  # key 用压平版与读侧同口径
                if _k in seen:  # 0923（auto 去重）：跨场已实证同打法，跳过
                    continue
                seen.add(_k)
                lines.append(f"- {v['type']} @ {v.get('endpoint','')}: payload {_p}"
                             f"（证据: {_ev}）")
            for l in loots:
                d = _deflag(re.sub(r"\s+", " ", str(l.get("data", ""))))[:150]  # 0927 _deflag：loot 里的旗串同源污染（bug5: 先脱敏后截断）
                _k = ("l", tgt, d[:60].rstrip())  # 0923（复核修复H）：去 source 段——LLM 措辞漂移致同数据重复收
                if _k in seen:  # 0923（auto 去重）
                    continue
                seen.add(_k)
                lines.append(f"- loot @ {re.sub(r'=>', '', str(l.get('source','')))} => {d}")  # 0923（复核修复I）：显式定界防 source 内 ": " 截错
            for nl in negs:
                _k = ("n", tgt, _nk(nl))  # 0923（否定去水）：归一 key 与读侧同口径
                if _k in seen:  # 0923（auto 去重）：同靶同否定结论不重复
                    continue
                seen.add(_k)
                lines.append(f"- [此路不通] {nl}")
            if len(lines) > 4:  # 0923（复核修复D）：行全被去重 → 只剩头部 → 不成空卡
                cards.append("\x00" + "\n".join(lines))
        # 补丁 52：路径级链卡——每个走通的 vtype 一张，逐步 tag@ep:payload，同族靶照抄整链
        for vt, cw in sorted((chains or {}).items()):
            if ("c", tgt, vt) in seen:  # 0923（auto 去重）：同靶同类链已收
                continue
            seen.add(("c", tgt, vt))
            tr = cw.get("trace") or []
            cl = [f"[chain卡 {base[:15]} {tgt} {vt}]",
                  f"src: {base}",
                  f"symptom: 目标 {tgt} 走通 {vt} 纵深链 @ {cw.get('ep','')}（{len(tr)} 步路径级实证）",
                  "action:"]
            for st in tr:
                a = list(st) + ["", "", ""] if isinstance(st, (list, tuple)) else [str(st), "", ""]
                cl.append(f"- {a[0]} @ {a[1]}: {re.sub(r'\s+', ' ', str(a[2]))[:160]}")  # 0923（复核修复M）：压平防断裂
            cl.append(f"- 复用: 同族靶找到 {vt} 入口后按上述顺序逐步打（每步 payload 已实证）；"
                      f"纵深产物若指向 rce/csrf 等他类，入账该类发现会自动激活对应链")
            cards.append("\x00" + "\n".join(cl))
    if cards:
        with open(OUT, "a", encoding="utf-8") as f:
            f.write("\n".join(cards) + "\n")
    return len(cards)


if __name__ == "__main__":
    import fcntl
    _lk = open("/tmp/harvest.lock", "w")
    try:  # 0923（修复Q）：非阻塞抢锁——attack Popen 与 cron flock/双场并发交叉时防双收（幂等下抢不到即退安全）
        fcntl.flock(_lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("harvest: 已有实例在跑，跳过（幂等）")
        raise SystemExit(0)
    n = harvest()
    print(f"harvest: 新增 {n} 张自动卡 → {OUT}")
