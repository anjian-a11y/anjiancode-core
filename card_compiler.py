#!/usr/bin/env python3
"""nuclei 卡编译器（0925 战略第 1 件"卡池规模化"产线端）
8.4 万 Wordfence nuclei 模板 → 结构化卡池 run/nuclei_pool.json，确定性转换零 LLM：
  slug 聚拢（fofa-query 优先，id 三段兜底）+ readme.txt 版本指纹 + affected 区间 + 原始攻击请求。
kind 分类：ver（探测+提版本+区间判定，可全自动实锤）/ detect（特征命中半自动）/
  exploit（带攻击请求块，最值钱）/ skip（无可用检测面）。
消费端：autoshot 二级卡册（playbook 未中 → WP 插件查本池直发）；attack.py wp_vuln 详情互补。
用法: venv/bin/python card_compiler.py [--audit N] [--limit N]
"""
import glob, json, os, random, re, sys, time
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "rag_src", "wp-nuclei", "nuclei-templates")
OUT = os.path.join(HERE, "run", "nuclei_pool.json")

FOFA_PLUG = re.compile(r"wp-content/plugins/([a-z0-9_-]+)/")
FOFA_THEME = re.compile(r"wp-content/themes/([a-z0-9_-]+)/")
ID_SLUG = re.compile(r"^CVE-\d{4}-\d+-([a-z0-9_]+?)-[0-9a-f]{8}-")
VER_DSL = re.compile(r"compare_versions\(\s*'?version\w*'?\s*,\s*['\"]([^'\"]+)['\"]")


def compile_one(fp):
    """单模板 → (slug, card) 或 None。异常只收文件读/解析（IO 边界），字段缺失走默认。"""
    try:
        with open(fp, encoding="utf-8") as f:
            t = yaml.safe_load(f)
    except Exception:
        return None
    if not isinstance(t, dict) or not t.get("http"):
        return None
    info = t.get("info") or {}
    meta = info.get("metadata") or {}
    slug = None
    for q in (meta.get("fofa-query"), meta.get("shodan-query"), meta.get("google-query")):
        m = FOFA_PLUG.search(str(q or "")) or FOFA_THEME.search(str(q or ""))
        if m:
            slug = m.group(1)
            break
    if not slug:
        m = ID_SLUG.match(str(t.get("id") or ""))
        slug = m.group(1).strip("_") if m else None
    if not slug:
        return None

    blocks = t["http"]
    blocks = blocks if isinstance(blocks, list) else [blocks]
    det, ver_regex, exploit = None, None, []
    for i, blk in enumerate(blocks):
        if not isinstance(blk, dict):
            continue
        method = str(blk.get("method") or "GET").upper()
        paths = blk.get("path") or []
        path = str(paths[0]).replace("{{BaseURL}}", "") if paths else ""
        words = [str(w) for mt in blk.get("matchers") or [] if isinstance(mt, dict)
                 and mt.get("type") == "word" for w in (mt.get("words") or [])]
        is_probe = "readme.txt" in path or "style.css" in path or path in ("", "/")
        if i == 0 and det is None and method == "GET" and is_probe:
            # 版本/指纹探测块（readme.txt Stable tag / style.css / 首页 generator）;
            # extractor regex 提版本（任意 name：version/version_by_generator/…）
            for ex in blk.get("extractors") or []:
                if isinstance(ex, dict) and ex.get("type") == "regex":
                    rgx = (ex.get("regex") or [""])[0]
                    if rgx and not ver_regex:
                        ver_regex = str(rgx)
            det = {"path": path, "contains": words[0] if words else slug, "ver_regex": ver_regex}
        elif method != "GET" or blk.get("body") or blk.get("raw") or not is_probe:
            # 攻击块：非 GET / 带 body/raw / GET 带参攻击探测路径（path 非静态探测面）
            exploit.append({"method": method, "path": path,
                            "body": str(blk.get("body"))[:600] if blk.get("body") else None,
                            "raw": str(blk.get("raw"))[:800] if blk.get("raw") else None,
                            "match": words[:3]})

    aff = list(dict.fromkeys(VER_DSL.findall(json.dumps(t, default=str))))
    cls = info.get("classification") or {}
    card = {"cve": cls.get("cve-id") or str(t.get("id") or "")[:40],
            "sev": str(info.get("severity") or ""),
            "cvss": cls.get("cvss-score"),
            "name": " ".join(str(info.get("name") or "").split())[:160]}
    if det and aff:
        card["kind"] = "ver"
    elif det:
        card["kind"] = "detect"
    elif not exploit:
        return None  # 无指纹面也无攻击面——弃
    if det:
        card["detect"] = det
    if aff:
        card["affected"] = ",".join(aff)
    if exploit:
        card["kind"] = "exploit"
        card["exploit"] = exploit[:3]
    return slug, card


def main():
    files = sorted(glob.glob(os.path.join(SRC, "*", "*.yaml")))
    limit = int(next((a.split("=")[1] for a in sys.argv if a.startswith("--limit=")), 0))
    audit_n = int(next((a.split("=")[1] for a in sys.argv if a.startswith("--audit=")), 0))
    if limit:
        files = files[:limit]
    pool, stats = {}, {"total": len(files), "ok": 0, "skip": 0, "kind": {}, "cards": 0}
    t0 = time.time()
    for n, fp in enumerate(files, 1):
        r = compile_one(fp)
        if not r:
            stats["skip"] += 1
        else:
            slug, card = r
            e = pool.setdefault(slug, {"plugin": slug, "cards": []})
            e["cards"].append(card)
            stats["ok"] += 1
            stats["cards"] += 1
            stats["kind"][card["kind"]] = stats["kind"].get(card["kind"], 0) + 1
        if n % 10000 == 0:
            print(f"  {n}/{len(files)} ok={stats['ok']} skip={stats['skip']} "
                  f"({time.time()-t0:.0f}s)", flush=True)
    # 同 slug 卡按严重度排（critical>high>medium>low），exploit 优先
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "unknown": 4}
    for e in pool.values():
        e["cards"].sort(key=lambda c: (c["kind"] != "exploit", order.get(c["sev"], 9)))
    pool = dict(sorted(pool.items()))
    stats["slugs"] = len(pool)
    pool = {"_说明": "nuclei 卡池（card_compiler.py 0925）：slug→cards。kind=ver(版本区间可全自动实锤)"
                    "/detect(特征半自动)/exploit(带攻击请求)。消费: autoshot 二级卡册 + wp_vuln 互补。",
            "_stats": stats, **pool}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(pool, f, ensure_ascii=False)
    print(f"[卡池] {stats['ok']}/{stats['total']} 编译（skip {stats['skip']}），"
          f"{stats['slugs']} 插件，{stats['kind']} → {OUT}（{time.time()-t0:.0f}s）")
    if audit_n:
        keys = [k for k in pool if not k.startswith("_")]
        for slug in random.sample(keys, min(audit_n, len(keys))):
            c = pool[slug]["cards"][0]
            print(f"[audit] {slug}: {c['cve']} kind={c['kind']} sev={c['sev']}")
            print(f"        detect={c.get('detect')}")
            print(f"        affected={c.get('affected')} exploit={len(c.get('exploit') or [])} 块")


if __name__ == "__main__":
    main()
