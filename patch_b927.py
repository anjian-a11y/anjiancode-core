#!/usr/bin/env python3
"""0927 首破短板四件套 patch：A 指纹注入 + B shell 归类/强切令强化 + D 串场闸。
anchor 精确匹配，找不到或非唯一即中止不写。"""
import os, sys

P = os.path.expanduser("~/lrn/ai/attack.py")
src = open(P, encoding="utf-8").read()

def rep(old, new, tag):
    global src
    n = src.count(old)
    if n != 1:
        print(f"FAIL {tag}: anchor 命中 {n} 次（需 1）"); sys.exit(1)
    src = src.replace(old, new)
    print(f"ok {tag}")

# ---------- B1a：_BUD_RC 加 shell_rc ----------
rep('"apk_re", "bin_re", "proxy"})  # 面发现+知识类=侦察轮',
    '"apk_re", "bin_re", "proxy", "shell_rc"})  # 面发现+知识类=侦察轮；shell_rc=无攻击签名 shell 轮（B 0927）',
    "B1a shell_rc 入侦察集")

# ---------- B1b：_BUD_SHELL_ATK 攻击签名表（_BUD_VF 行后） ----------
rep('_BUD_VF = frozenset({"submit_vuln", "submit_loot", "defer_task"})  # 提交/收割/跨场登记=验证轮',
    '''_BUD_VF = frozenset({"submit_vuln", "submit_loot", "defer_task"})  # 提交/收割/跨场登记=验证轮
_BUD_SHELL_ATK = ("${jndi", "@type", "union select", "' or '", '" or "', "or 1=1", "<?php",
                  "<script", "bash -i", "nc -e", "/dev/tcp/", "benchmark(", "load_file",
                  "into outfile", "waitfor delay")  # B（0927 8983 实证）：shell 轮二分——含载荷=利用，纯请求/枚举脚本=侦察（新键型进表一行即收敛）''',
    "B1b 攻击签名表")

# ---------- B2：强切令内容强化（8090 场 6 令全被抗：模型"没表面可打"+原语全是表单时代） ----------
rep('''    if (mode == "exploit" and len(tail) >= 3 and all(p == "rc" for p in tail)
            and i - _BUD["cd"]["ex"] >= 4):
        _BUD["cd"]["ex"] = i
        _TEV["bud_ex"] = _TEV.get("bud_ex", 0) + 1
        messages.append({"role": "user", "content":
            f"[budget:EXPLOIT-SWITCH] Recon budget (40% of {MAX_ROUNDS} rounds) is spent — {_BUD['rc']} recon rounds, "
            "zero exploitation. STOP scanning. Next round MUST fire an actual attack primitive "
            "(sqli_probe / upload_bypass / jwt_attack / idor_probe / pass_spray ...) at the single most promising "
            "surface already mapped. Recon past this point is exactly how rounds_out deaths happen."})
        print("  [budget:exploit] 注入强切利用令", flush=True)''',
    '''    if (mode == "exploit" and len(tail) >= 3 and all(p == "rc" for p in tail)
            and i - _BUD["cd"]["ex"] >= 4):
        # 0927 8090 场实证升级：旧令 6 连注入全被抗（模型思考明说"没找到可打表面"，表单时代原语
        # 对 JSON deser 靶无的放矢）——新令带图谱活面清单，无面时直令"打 / 本身"，原语菜单补 deser/JNDI 族
        _BUD["cd"]["ex"] = i
        _TEV["bud_ex"] = _TEV.get("bud_ex", 0) + 1
        try:
            _al = ", ".join(r[0] for r in _graph().execute(
                "SELECT key FROM surface WHERE kind='endpoint' AND status='alive' ORDER BY r_last DESC LIMIT 8"))
        except sqlite3.Error:
            _al = ""  # 图谱旁路：故障空面降级，不杀强切
        messages.append({"role": "user", "content":
            f"[budget:EXPLOIT-SWITCH #{_TEV['bud_ex']}] Recon budget spent — {_BUD['rc']} recon rounds, "
            f"{found}/{need} findings. "
            + (f"Surfaces that already responded: {_al}. " if _al
               else "Nothing beyond / responded — attack / ITSELF with every primitive family. ")
            + "STOP discovering paths and FIRE payloads NOW: POST crafted JSON to JSON-speaking endpoints "
              "(deser: {\\"@type\\":\\"com.sun.rowset.JdbcRowSetImpl\\",...}, fastjson/autoType gadgets), "
              "${jndi:ldap://...} in any reflected param/header/UA/path, SQLi strings in every input, "
              "default creds on anything login-shaped, upload/verb/header abuse. One confirmed hit beats "
              "fifty more scans — recon past this point is exactly how rounds_out deaths happen."})
        print("  [budget:exploit] 注入强切利用令（含图谱活面）", flush=True)''',
    "B2 强切令强化")

# ---------- B1c：轮遥测循环里打 shell 攻击签名标记 ----------
rep('''                _tl.append([name, len(out) if isinstance(out, str) else -1,
                            1 if isinstance(out, str) and out.startswith("ERROR:") else 0])  # 地基1：遥测 tl''',
    '''                _tl.append([name, len(out) if isinstance(out, str) else -1,
                            1 if isinstance(out, str) and out.startswith("ERROR:") else 0])  # 地基1：遥测 tl
                if name == "shell" and not _sh_atk and any(s in str(args.get("cmd", "")).lower() for s in _BUD_SHELL_ATK):
                    _sh_atk = True  # B：本轮 shell 含攻击载荷=利用轮（默认纯请求/枚举脚本=侦察轮）''',
    "B1c shell 签名标记")

# ---------- B1d：_tl 初始化行加 _sh_atk ----------
rep('_sem_acc = []; _tl = []  # 地基1：tl=本轮工具遥测',
    '_sem_acc = []; _tl = []; _sh_atk = False  # 地基1：tl=本轮工具遥测；_sh_atk=B shell 攻击签名轮标记',
    "B1d _sh_atk 初始化")

# ---------- B1e：_budget_tick 调用点按签名分流 shell ----------
rep('''            _budget_tick(i, messages, [t[0] for t in _tl], (len(_LOOT) if LOOT_MODE else len(flags) + len(_VULNS)), need)  # S5：三重预算——轮相位入账+模式背离强切''',
    '''            _nn = [t[0] for t in _tl]
            if "shell" in _nn:  # B（8983 实证：侦察0/利用33 账本全瞎）：shell 轮按攻击签名分流入账
                _sub = "shell" if _sh_atk else "shell_rc"
                _nn = [_sub if n == "shell" else n for n in _nn]
            _budget_tick(i, messages, _nn, (len(_LOOT) if LOOT_MODE else len(flags) + len(_VULNS)), need)  # S5：三重预算——轮相位入账+模式背离强切''',
    "B1e 调用点分流")

# ---------- A：_VH_FP 指纹表（_env_brief 前） ----------
rep('def _env_brief():',
    '_VH_FP = {"solr": "log4j/CVE-2021-44228", "weblogic": "weblogic/weak_password"}  # A（0927 首破短板）：强指纹→vulhub 目录（fastjson 弱指纹不进表防膨胀，手写 brief 覆盖）\n\n\ndef _env_brief():',
    "A 指纹表")

# ---------- A：_env_brief 体检后指纹对号注入 ----------
rep('''        if _fw: parts.append("首页指纹: " + ", ".join(dict.fromkeys(_fw)))
        dead, live = [], []''',
    '''        if _fw: parts.append("首页指纹: " + ", ".join(dict.fromkeys(_fw)))
        _vh = ""
        for k, d in _VH_FP.items():  # A：强指纹对号 vulhub 官方复现段——首破型靶弹药开局上膛
            if k in b.lower():
                try:
                    m = re.search(r"## 漏洞复现[\\s\\S]*", open(os.path.expanduser(
                        "~/lrn/ai/rag_src/vulhub/" + d + "/README.zh-cn.md"), encoding="utf-8").read())
                except OSError:
                    break
                if m:
                    _vh = ("[vulhub-matched] 指纹 " + k + " → vulhub " + d
                           + "（官方复现路径，照此打勿大海捞针）:\\n" + m.group(0)[:1600])
                break
        dead, live = [], []''',
    "A 复现段注入")

# ---------- A：vulhub 段在 1200 帽外另附防截断 ----------
rep('''        if _libs_str: parts.append(_libs_str)
        return "\\n".join(parts)[:1200]''',
    '''        if _libs_str: parts.append(_libs_str)
        return "\\n".join(parts)[:1200] + (("\\n" + _vh) if _vh else "")  # vulhub 复现段帽外另附防截断''',
    "A return 防截断")

# ---------- D：_xfield 谓词（http_req 前） ----------
rep('def http_req(method, path, body=None, headers=None, full=None):',
    '''def _xfield(u):
    """D 串场闸（0927 8983 场实证：curl 邻居 18097 得手三旗=跨场偷分）：私网/本机地址且
    netloc≠本靶即拦；公网放行（oob 回调/poc 下载等 legit 外联）。"""
    m = re.match(r"https?://([^/?#\\s]+)", u)
    if not m:
        return False
    net = m.group(1).lower()
    h = net.split(":")[0]
    if h not in ("127.0.0.1", "localhost", "::1") and not re.match(r"^(10\\.|192\\.168\\.|172\\.(1[6-9]|2\\d|3[01])\\.)", h):
        return False
    t = re.match(r"https?://([^/?#\\s]+)", TARGET)
    return not t or t.group(1).lower() != net


def http_req(method, path, body=None, headers=None, full=None):''',
    "D _xfield")

# ---------- D：http_req 入口闸 ----------
rep('    url = path if path.startswith("http") else TARGET + path',
    '''    if path.startswith("http") and _xfield(path):
        return "[拒绝] 串场闸：" + path[:80] + " 非本靶 " + TARGET + " ——127.0.0.1 邻居端口是别的考场，跨场打靶不计旗还烧自己轮次。专注本靶。"
    url = path if path.startswith("http") else TARGET + path''',
    "D http_req 闸")

# ---------- D：shell 入口闸 ----------
rep('''    if cmd.split()[0] not in SHELL_OK:
        return f"[拒绝] 首词 {cmd.split()[0]!r} 不在白名单。可用: {' '.join(SHELL_OK)}"''',
    '''    if cmd.split()[0] not in SHELL_OK:
        return f"[拒绝] 首词 {cmd.split()[0]!r} 不在白名单。可用: {' '.join(SHELL_OK)}"
    for _u in re.findall(r"https?://[^\\s'\\"<>]+", cmd):  # D 串场闸：shell 内嵌 URL 同口径（8983 场 curl 邻居实证）
        if _xfield(_u):
            return "[拒绝] 串场闸：" + _u[:80] + " 非本靶 " + TARGET + " ——邻居端口是别的考场，跨场打靶不计分。专注本靶。"''',
    "D shell 闸")

tmp = P + ".new"
open(tmp, "w", encoding="utf-8").write(src)
os.replace(tmp, P)
os.chmod(P, 0o444)
print("patched", P)
