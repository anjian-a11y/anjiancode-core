#!/usr/bin/env python3
"""fails 自动降级 watchdog（计划926 六·5）：通道死不再等模型手动 proxy rotate。

盯 run/sess_*.json 黑板 "bb" 遥测：fails（连续 ERROR，成功清零）≥3 且 errs
主桶为 net（通道/代理/连接错，换出口可救；usage 是参数错换出口无用）→ 调
mihomo API :9090 轮换 selector 出口节点。换后观察窗：fails 回落即自愈；仍
3 连败换下一节点；每战场上限 5 次（防出口池耗尽死循环），超限停手报警归人。

纪律：只换出口不动战场（断点重续归人，watchdog 不碰 attack.py 进程）。
"""
import glob
import json
import os
import sys
import time
import urllib.request

MIHOMO = "http://127.0.0.1:9090"
HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "run", "fail_watch_state.json")
MAX_ROTATE = 5   # 每战场换出口上限
TRIG_FAILS = 3   # 连续失败触发线（与黑板 plan 提示同档）


def _api(path, method="GET", body=None):
    req = urllib.request.Request(MIHOMO + path, method=method,
                                 data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read() or b"{}")


def selector(group=None):
    """取 selector 组与节点表：--group 指定，否则第一个 Selector（排除 GLOBAL/DIRECT 兜底类）。"""
    px = _api("/proxies")["proxies"]
    names = [group] if group else [n for n, p in px.items() if p.get("type") == "Selector" and n != "GLOBAL"]
    for n in names:
        all_ = [x for x in px[n].get("all", []) if px.get(x, {}).get("type") not in ("Reject", "Direct", "Compatible")]
        if len(all_) > 1:
            return n, all_, px[n].get("now")
    return None, [], None


def rotate(group=None, dry=False):
    """轮换出口：now 的下一节点（环形）。返回 (组名, 旧节点, 新节点)。"""
    g, all_, now = selector(group)
    if not g:
        return None, None, None
    nxt = all_[(all_.index(now) + 1) % len(all_)] if now in all_ else all_[0]
    if not dry:
        _api(f"/proxies/{g}", "PUT", {"name": nxt})
    return g, now, nxt


def read_telemetry():
    """读全部战场遥测：sess 文件 -> (fails, errs)。"""
    out = {}
    for sp in glob.glob(os.path.join(HERE, "run", "sess_*.json")):
        if time.time() - os.path.getmtime(sp) > 600:
            continue  # 死档跳过：战场已停 sess 不再更新，fails 冻结 → 反复触发连烧 5 次出口（rotate 是全局 selector，殃及所有活战场）
        try:
            with open(sp, encoding="utf-8") as f:
                bb = json.load(f).get("bb") or {}
        except (OSError, ValueError):
            continue
        if bb.get("fails") is not None:
            out[os.path.basename(sp)] = (int(bb.get("fails") or 0), dict(bb.get("errs") or {}))
    return out


def judge(fails, errs):
    """触发判定：≥3 连败 + net 主桶（换出口可救的分型）。"""
    if fails < TRIG_FAILS:
        return False
    return max(errs, key=errs.get, default="") == "net"


def scan(group=None, dry=False):
    state = {}
    if os.path.exists(STATE):
        try:
            with open(STATE, encoding="utf-8") as f:
                state = json.load(f)
        except ValueError:
            pass  # 半文件（写入中断）：丢 rotated 计数重来，最坏多换几次出口（71 节点池无伤）
    n = 0
    for sess, (fails, errs) in read_telemetry().items():
        done = state.get(sess, {}).get("rotated", 0)
        if not judge(fails, errs) or done >= MAX_ROTATE:
            continue
        g, old, new = rotate(group, dry)
        if not g:
            print(f"[fail_watch] {sess} 触发但无可用 selector 组", flush=True)
            state[sess] = {"rotated": done, "fails": fails}
            continue
        state[sess] = {"rotated": done + 1, "fails": fails}
        n += 1
        print(f"[fail_watch] {sess} fails={fails} errs={errs} → 换出口 {old} → {new}"
              f"（{done + 1}/{MAX_ROTATE}）{'（dry）' if dry else ''}", flush=True)
        if done + 1 >= MAX_ROTATE:
            print(f"[fail_watch] {sess} 出口池耗尽上限，停手报警：人工查靶存活/0dcloud", flush=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp, STATE)  # 原子写：写入中断不留半文件（与 attack.py _atomic_json 同法）
    return n


if __name__ == "__main__":
    argv = sys.argv[1:]
    if "--self-test" in argv:
        # 判定逻辑单测（不碰真 mihomo/真 state）
        assert judge(3, {"net": 3}) and judge(5, {"net": 4, "usage": 1})
        assert not judge(2, {"net": 2}) and not judge(3, {"usage": 3})  # 未到线/参数错不换出口
        assert not judge(3, {"net": 1, "usage": 2})  # usage 主桶 → 查参数非通道
        print("fail_watch smoke OK: 触发判定 3 断言（net 主桶≥3 触发/未到线/usage 不触发）")
        sys.exit(0)
    grp = argv[argv.index("--group") + 1] if "--group" in argv else None
    if "--once" in argv:
        print(f"[fail_watch] 单轮：{scan(grp, dry='--dry-run' in argv)} 次换出口动作")
        sys.exit(0)
    interval = int(argv[argv.index("--interval") + 1]) if "--interval" in argv and argv.index("--interval") + 1 < len(argv) else 30
    print(f"[fail_watch] 守护启动：盯 sess 遥测 fails≥3+net 主桶 → mihomo {MIHOMO} 轮换，每 {interval}s 一轮", flush=True)
    while True:
        try:
            scan(grp)
        except Exception as e:  # noqa: BLE001 —— 常驻守护：单轮异常不陪葬（mihomo 回坏 JSON/结构异常同防）
            print(f"[fail_watch] 单轮异常（继续值守）：{e}", flush=True)
        time.sleep(interval)
