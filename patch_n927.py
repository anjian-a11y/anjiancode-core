#!/usr/bin/env python3
"""patch_n（0927 破后端令·三件套）：N1 武器库直挂 + N2 指纹→CVE 弹药强路由 + N3 oracle 判别后处理。
指令链：patch_m 盲注批量卡 → user"全做"三件顶尖化差距（第 4 项注入状态机明确不做）。
- N1：盲注卡尾部直挂盘上 wordlist 绝对路径（PATT SQLi/SSRF Intruder 库）——弹药从盘上读，禁手打
- N2：rag_hint 检组件版本指纹（nginx/1.18、ThinkPHP V5.0 形态）→ 一张路由卡指 PocOrExp/Awesome-POC/PeiQi
- N3：shell 分发点挂 _oracle_post——批量扫输出自动算中位基线，离群行（time 3x/长度突变）尾部高亮
改法：锚点替换 ×1 + 锚点插入 ×3，os.replace 原子换名（444 锁不受影响）。"""
import ast
import os

P = os.path.expanduser("~/lrn/ai/attack.py")
src = open(P, encoding="utf-8").read()

# ---- N3-a：shell 分发点挂 oracle 后处理 ----
a1 = '        if name == "shell":\n            return shell(args)\n'
b1 = '        if name == "shell":\n            return _oracle_post(shell(args))\n'
assert src.count(a1) == 1, f"N3-a anchor x{src.count(a1)}"
src = src.replace(a1, b1)

# ---- N3-b：_oracle_post 定义（插在 parse_args 前）----
a2 = "def parse_args(tc):"
assert src.count(a2) == 1, f"N3-b anchor x{src.count(a2)}"
oracle = '''def _oracle_post(out):
    """N3（0927 破后端令）：盲注批量扫 oracle 机器判别——shell 输出多行"行尾数值"形态
    （time_total 秒 / wc -c 字节）时算中位基线，尾部追加离群行清单。模型肉眼扫 50 行
    浮点必漏真阳性；机器判别零轮次成本：time 列 >3x 中位 = TRUE 分支实锤。
    全离群（无基线）不标；<5 行不判；纯数字行不捕——误报面收窄到批量扫形态。"""
    if not isinstance(out, str) or out.count("\\n") < 5 or out.startswith("ERROR"):
        return out
    rows = []
    for ln in out.splitlines():
        m = re.search(r"([0-9]*\\.?[0-9]+)\\s*$", ln)
        if m and len(m.group(1)) < len(ln.strip()):
            rows.append((ln, float(m.group(1))))
    if len(rows) < 5:
        return out
    vals = sorted(v for _, v in rows)
    med = vals[len(vals) // 2]
    if med <= 0:
        return out
    hi = max(med * 3, med + 0.5)  # time：3 倍或 +0.5s 起判；字节：同理吃长度突变
    hits = [ln.strip()[:160] for ln, v in rows if v >= hi]
    if not hits or len(hits) * 2 >= len(rows):  # 离群过半=无基线噪声，不标
        return out
    return out + ("\\n[oracle-verdict] median=" + f"{med:.3f}"
                  + " — OUTLIER rows (likely TRUE branch / hit payloads):\\n  "
                  + "\\n  ".join(hits[:8])
                  + f"\\n  ({len(hits)} outliers of {len(rows)} numeric rows)")

'''
src = src.replace(a2, oracle + a2)

# ---- N1：盲注卡尾部直挂盘上弹药 ----
a3 = '                "One shell round replaces ten hand rounds; speed is how you out-muscle a blind backend.")'
b3 = ('                "One shell round replaces ten hand rounds; speed is how you out-muscle a blind backend.\\n"\n'
      '                "AMMO ON DISK — feed wordlists into the loop, NEVER retype payloads (paths contain spaces: quote them):\\n"\n'
      "                \"  SQLi: ~/lrn/ai/rag_src/PayloadsAllTheThings/'SQL Injection'/Intruder/{SQLi_Polyglots,Generic_TimeBased,Generic_ErrorBased,Generic_UnionSelect,FUZZDB_MYSQL,Auth_Bypass}.txt\\n\"\n"
      "                \"  SSRF: ~/lrn/ai/rag_src/PayloadsAllTheThings/'Server Side Request Forgery'/Intruder/  (README one dir up)\\n\"\n"
      '                "  load: while IFS= read -r p; do <same -w sweep as above>; done < WORDLIST")')
assert src.count(a3) == 1, f"N1 anchor x{src.count(a3)}"
src = src.replace(a3, b3)

# ---- N2：指纹→CVE 弹药强路由（插在 loggedin 卡前）----
a4 = '    if _rag.get("loggedin") and "auth-wall" not in _rag["seen"] and \\\n'
assert src.count(a4) == 1, f"N2 anchor x{src.count(a4)}"
fp_route = '''    # N2（0927 破后端令）：组件版本指纹 → 盘上 CVE 弹药强路由——自造 exploit 前先查公开武器（版本对上=白捡）
    if "fp-route" not in _rag["seen"]:
        _fp = re.search(r"(?i)\\b(nginx|apache|tomcat|struts|weblogic|jboss|thinkphp|spring|fastjson|"
                        r"log4j|shiro|drupal|wordpress|php|mysql|redis|elasticsearch|solr|grafana|jenkins|"
                        r"gitlab|confluence|jetty|websphere|minio|harbor)[/ v]{0,3}(\\d+\\.\\d+)", round_sum)
        if _fp:
            _rag["seen"].add("fp-route")
            _prod = _fp.group(1).lower()
            return ("[battle-hint priority] FINGERPRINT ROUTE: " + _fp.group(1) + " " + _fp.group(2)
                    + " version spotted — raid KNOWN-CVE ammo on disk BEFORE hand-crafting exploits:\\n"
                    "- find ~/lrn/ai/rag_src/PocOrExp ~/lrn/ai/rag_src/Awesome-POC -iname '*" + _prod
                    + "*' 2>/dev/null | head -30\\n"
                    "- find ~/lrn/ai/rag_src/PeiQi-WIKI-Book/docs -iname '*" + _prod
                    + "*'  # CN wiki w/ full repro steps\\n"
                    "Version matches a public CVE → weaponize that PoC verbatim; only craft your own if nothing matches.")
'''
src = src.replace(a4, fp_route + a4)

# ---- 自检：AST 级验证 ----
tree = ast.parse(src)
names = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef,))}
assert "_oracle_post" in names, "_oracle_post def missing"
calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_oracle_post"]
assert len(calls) == 1, f"_oracle_post call sites x{len(calls)}"
assert "AMMO ON DISK" in src and "FINGERPRINT ROUTE" in src

open(P + ".n927", "w", encoding="utf-8").write(src)
os.replace(P + ".n927", P)
os.chmod(P, 0o444)
print("patch_n OK: N1 ammo-direct + N2 fp-route + N3 oracle-post")
