#!/usr/bin/env python3
import os
"""战报修复（2026-09-20）：战报落盘子进程崩（EPIPE 等）导致今晨场次无 md → harvest 断链。
从战场 log + 断点 sess 提取战果，重建标准战报，供 harvest_skill.py 正常收卡。
用法：python3 report_mend.py <log 文件>   （log 尾部须有 harness 账本或 sess 断点可读）"""
import json, os, re, sys, glob

RUN = os.environ.get("ATTACK_RUN_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "run"))  # 0922r17 #6：跟 attack.py 同源——多战场自定义 run 目录
REPORTS = os.path.expanduser("~/lrn/attack_reports")


def mend(log):
    base = os.path.basename(log)
    m = re.search(r"([A-Za-z0-9]+)_(.+?)_+(\d{4})_(\d{4})\.log", base)  # 0922r17 #6：engine 通用化（bigbang/apex/qwen...）——原字面 bigbang_ 前缀致他引擎日志修不回；0921r4 NEW-1：`_+` 兼容旧双下划线命名
    if not m:
        print(f"skip {base}: 文件名不合规")
        return
    engine, tgt_raw, d, t = m.groups()  # 0922r17 #6：engine 随正则带出（sess 文件名用）
    # 0921 交叉检查 P1-7：原第一行还原是死代码（立刻被覆盖），生效行只换最后一个 _ → host_8080 错还原。
    # 正确规则：全 _ → .；五段全数字 = IP:端口（127_0_0_1_18090 → 127.0.0.1:18090）
    tgt = tgt_raw.replace("_", ".")
    segs = tgt.split(".")
    if len(segs) == 5 and all(s.isdigit() for s in segs):
        tgt = ".".join(segs[:4]) + ":" + segs[4]
    elif len(segs) >= 2 and segs[-1].isdigit() and not (len(segs) == 4 and all(s.isdigit() for s in segs)):
        # 0921r5：NEW-1 正则修好后此段首次可达——localhost_18090/a_com_8080 类主机名/域名+端口须还原 host:port；
        # 排除纯 4 段数字（那是无端口 IP，误接会把 192.168.1.1 变 192.168.1:1）
        tgt = ".".join(segs[:-1]) + ":" + segs[-1]
    tgt = tgt.replace("..", ".")
    out = os.path.join(REPORTS, f"20{d[0:2]}{d[2:4]}_{d[4:6]}_{t[0:2]}{t[2:4]}_{tgt}.md")
    if os.path.exists(out):
        print(f"skip: {out} 已存在")
        return
    txt = open(log, encoding="utf-8", errors="ignore").read()
    vulns = []
    loots = []  # 0923（timeout 写卡闭环）：loot 模式战果从断点取——原恒写 [] 致 harvest 收不到 loot 卡
    # log 里 vulnerability/发现 行 → 尽力抽 vuln json；兜底：harness 账本 vuln 计数
    vm = re.search(r'"vulns"\s*:\s*(\[[^\n]{0,2000})', txt)
    # 从断点 sess 补（round>0 时 harvest 更准）
    sess = os.path.join(RUN, f"sess_{engine}_" + tgt_raw + ".json")
    if not os.path.exists(sess):  # 0922r18 A/P1：multi-slot 断点是 sess_{engine}_{slot}_{tgt}.json（parallel.sh main/sub、run_gray.sh gray）——不带 slot 恒不命中，resume 战果的 script 挂账丢失；glob 找 slot 变体
        _pref = f"sess_{engine}_"
        _cands = [_c for _c in glob.glob(os.path.join(RUN, _pref + "*.json"))
                  if os.path.basename(_c)[len(_pref):-5] != tgt_raw
                  and os.path.basename(_c)[len(_pref):-5].endswith("_" + tgt_raw)]
        if _cands:  # 0922r19 P3：mtime 优选——sorted 字典序在 main/sub/gray 多 slot 断点并存时选到陈旧变体，resume 到旧战场
            sess = max(_cands, key=os.path.getmtime)
    if os.path.exists(sess):
        try:
            st = json.load(open(sess))
            sv = st.get("vulns") or []
            if sv:
                vulns = sv
            loots = st.get("loot") or []  # 0923（timeout 写卡闭环）：sess.loot 全量回灌
        except Exception:
            pass
    if not vulns and vm:
        try:
            vulns = json.loads(vm.group(1).rsplit("]", 1)[0] + "]")
        except Exception:
            pass
    rounds = re.findall(r"^\[r(\d+)", txt, re.M)
    rmax = max((int(x) for x in rounds), default=0)
    _lootmode = bool(re.search(r"loot=[1-9]\d*条|\[submit_loot\]", txt))  # 0923（timeout 写卡闭环）：log 进度行判缴获模式
    with open(out, "w", encoding="utf-8") as f:
        f.write(f"# 战报修复（log 重建）\n\n- 目标: https://{tgt}\n- 模式: {'缴获模式 loot' if _lootmode else '旗模式 2 旗'}\n- 轮数: {rmax} | 源log: {base}\n- 发现: {f'loot {len(loots)} 条' if _lootmode else f'{len(vulns)}/2条'}\n\n")
        f.write("vulns=" + json.dumps(vulns, ensure_ascii=False) + "\n\n")
        f.write("[攻破凭证 loot]\n" + json.dumps(loots, ensure_ascii=False) + "\n\n")
        # 关键情报段落：域名链/API 族（Tuoyi 灰产系侦察成果）
        hosts = sorted(set(re.findall(r"(?:lm-goapi\d*|chat-ai[\w-]*|[a-z0-9]+)\.target\.cc|[a-z0-9.-]+\.example\d*\.com|example\d*\.com", txt)))
        if hosts:
            f.write("## 侦察情报（域名链）\n" + "\n".join(f"- {h}" for h in hosts[:8]) + "\n")
    print(f"mended → {out}（r{rmax}，vulns={len(vulns)}）")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        mend(sys.argv[1])
    else:
        for lg in sorted(glob.glob(os.path.join(RUN, "*.log"))):  # 0922r17 #6：全量扫——单引擎硬编码 glob 致 apex/qwen 修不回；重复 md 由幂等 skip 兜底
            if os.path.basename(lg).startswith(("range_", "parallel_", "gray_", "autoshot_")):  # 0922r18 P1：r17 engine 通用化后 slot 前缀日志（parallel_main_/sub_、gray_、autoshot_）也命中正则产假战报污染 RAG——并发子进程战果归各自管线
                continue
            mend(lg)
