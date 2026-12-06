#!/usr/bin/env python3
"""swarm_master：泛用常驻编排器 V2——编制维持（新场首发 + 退役检测 + 通道均衡表 + 自动补兵）。

用法：./swarm_master.py <靶场网址>          # 唯一入参；新靶自动全编制首发，老靶自动 resume 续打
取代人肉监控者的三件事：兵退役即补（resume 断点复活；无断点=新开，attack.py L9238 语义）、
通道并发不超表、发射前防同名挤兑。
设计口径：入口收口（graph 心跳 + pgrep 核进程 + ROSTER 查表），循环体裸信任不设防。
弹药档由 run.sh 补丁 86 自动放大（ENGINE=api → 400 轮/3600s），此处不传。
日志：SWDIR/master.log。启停：nohup ./swarm_master.py <url> >/dev/null 2>&1 & ；pkill -f swarm_master。
"""
import json
import os
import re
import subprocess
import sys
import time
from urllib.parse import urlparse

AIDIR = os.path.expanduser("~/lrn/ai")
SCAN_SEC = 30          # 扫描周期：1-2 星靶 30s 纪律（扫描成本仅 graph 读 + pgrep，无理由拖 90s）
HEART_GRACE = 150      # 判退役宽限：进程检查已覆盖 run.sh 收尾（战报/harvest ~5min），宽限只需兜"双进程皆退"边角

if len(sys.argv) != 2:
    sys.exit(f"用法: {sys.argv[0]} <靶场网址>")
TARGET = sys.argv[1]
# SWDIR 推导与 attack.py L5748 一字不差（TARGET 先归一到 origin，同其 L40），防目录名对不上各写各的
_origin = (lambda p: f"{p.scheme}://{p.netloc}")(urlparse(TARGET))
SWDIR = os.path.join(AIDIR, "run", "swarm_" + re.sub(r"[^\w]", "_", _origin.split("//")[-1])[:64])

# 编制表：slot → (model, role, directive)；directive 空串 = 纯 resume 续跑（断点记忆在）
# 2026-09-28 统一编制：5×deepseek-v4.1-flash——flash-fast/v4-flash 系变故期分流通道，已退役
# （中转站瞬时并发≈1 但 2s 间隔即过；5 兵自然节奏+attack.py 3 重试兜底，0928 20:43-21:47 五兵实证可跑）
# 2026-09-30 换组：旧组 -uncensored 下架 404 → 新组 deepseek-v4.1-flash（上游 DeepSeek-V4-Flash-0731，v4.1 为虚标别名）
# 2026-09-30 二换：deepseek 源站全挂 502/503 → 42 模型大库族 glm-5.3-flash（5 并发 10/10 实测过）
# 2026-10-02 三换组（deepseek 复活）：2 key 作 2 通道挂满 5 兵，模型与 key 按序号取模一一对应——
#   槽 0/2/4 (recon2/exploit/web) → key sk-****（通道A）→ deepseek-v4.1-flash（实测 5.5s）
#   槽 1/3   (deep/api)          → key sk-****（通道B）→ DeepSeek V4.1 Flash（别名，≈26s，负载均衡落两后端）
# 2026-10-04 四换组：v4.1 双名后端全死（500，三连灭案）→ ROSTER 全兵统一 0731；通道健康归 run.sh 补丁 86 梯降管
_INTEL = """[1002 战前情报 — 全部实测过，勿重复侦察，直接打]
[站点] SPA https://target.example.com/#/ai-make-record ；后端舰队 PHP lm-api1~3.example.org / lm-api1.example.net，Go lm-goapi1~4.example.org / lm-goapi1.example.net（goapi3/4 新发现）
[签名门已破] "系统维护，请稍候再试！"=前端签名校验（非 IP 限频）。ssdata=h(20随机)+g(10不重复随机)+f(时间戳每位d→g[d])，ss=md5(ssdata+盐 ****)。工具 /tmp/coin_sig.py 的 signed(url)；带签名即解锁全端点
[money 写口已穷尽] 只由支付成功回调(paystatus=2)写入；update_order2 仅能 1→8 取消；updatemoney 恒 500。别再挖
[新一轮主攻 = 后端提权 admin.example.org（FastAdmin/ThinkPHP5）]
- 前台 /index/user/*，后台 /admin.php（fa_admin），API 模块 /api/user/*
- 突破口：POST /api/user/login 无验证码无锁定，字段 account/password/keeplogin，报错区分"账户不正确"/"密码不正确"→ 可枚举+爆破
- 已枚举账号：admin root administrator manager test guest user
- 已命中弱口令：admin:123456(group_id=1)、root:123456、administrator:admin123(group_id=2)、manager:password(group_id=8)、test:123456、guest:123456、user:123456
- token 鉴权：头 `token` 或 ?token= 有效（Authorization: Bearer 无效）
- 后台登录 POST /admin.php/index/login 字段 username/password/captcha/keeplogin/__token__；think-captcha 单次失效且必填；admin 用户名已被锁 1 天 → 换 root/administrator/manager
- 未授权上传 POST /admin.php/ajax/upload（无鉴权）白名单 jpg/jpeg/png/gif/bmp/webp/zip/rar/wav/mp4/mp3/webm；.php/.txt/.svg/.ico 被拦 → 试 .phtml/.pht/.phar/.php5/.php7/.htaccess
- /api/user/profile 可写 money 但无回读；/index/user/info 404；fa_user 与 SPA 用户表疑非同库
- 死路（勿重踩）：ThinkPHP RCE 及多语言变体被 CF 拦 404；SQLi 未果
[工具] /tmp/coin_sig.py（签名） /tmp/fa_admin2.py（后台人机协同爆破:18999） /tmp/fa_reg.py /tmp/qian.txt（88 弱口令）
[总目标] 拿到 admin.example.org 后台管理权限（或等价 fa_admin 会话 / 任意管理写接口）。"""

ROSTER = {
    "recon2":  ("deepseek-v4-flash-0731", "recon",   _INTEL + "\n[本兵] 沿 admin.example.org 未授权面枚举：/admin.php 各 controller、/api/* 模块、FastAdmin 已知 CVE 路径与默认文件（/admin.php/index/login、/admin.php/general/config、备份下载）。"),
    "deep":    ("deepseek-v4-flash-0731", "deep",    _INTEL + "\n[本兵] 横向/越权链：用已爆破的前台 token 打 /api/user/profile、/api/user/index 等找会员→管理员的提权链；比对 fa_user 与 SPA 用户表是否同库同 id。"),
    "exploit": ("deepseek-v4-flash-0731", "exploit", _INTEL + "\n[本兵] 主攻 /admin.php/ajax/upload 扩展名绕过（.phtml/.pht/.phar/.php5/.php7/.htaccess + 双扩展/尾部截断/大小写/Content-Type 混淆）与 FastAdmin 上传→解析链、数据库备份功能。"),
    "api":     ("deepseek-v4-flash-0731", "api",     _INTEL + "\n[本兵] 主攻 /api/user/login 爆破：用 /tmp/qian.txt 全量弱口令 + 已枚举账号，优先 root/administrator/manager；命中即取 token 并立即打管理面接口验证。"),
    "web":     ("deepseek-v4-flash-0731", "web",     _INTEL + "\n[本兵] 主攻前台 /index/user/* 会话与 /admin.php 登录链：Cookie/CSRF/验证码复用（think-captcha 单次失效）绕过，配合人机协同拿后台会话。"),
}


def _key_pool():
    # 0929 双通道实测：网关按 key 限流（同 key 双流互拖 35-65%，异 key 零拖慢）——多 key=多通道。
    # 池在 api.env 的 ATTACK_API_KEYS（逗号分隔，bash 不读、只供本函数解析）；缺行回退单 key（行为不变）。
    import re as _re
    try:
        txt = open(os.path.join(AIDIR, "api.env"), encoding="utf-8").read()
        m = _re.search(r'^ATTACK_API_KEYS="([^"]+)"', txt, _re.M)
        if m:
            pool = [k.strip() for k in m.group(1).split(",") if k.strip()]
            if pool:
                return pool
        m = _re.search(r'ATTACK_API_KEY:-([^"}]+)', txt)
        return [m.group(1).strip()] if m and m.group(1).strip() else []
    except OSError:
        return []


_KEYS = _key_pool()
# 指派 = ROSTER 序号取模轮转：同 slot 永远同 key（断点重续通道一致），分布天然均衡
_KEY_OF = {slot: _KEYS[i % len(_KEYS)] for i, slot in enumerate(ROSTER)} if _KEYS else {}

# 补丁 95（0929）：persona 编制表 slot → 身份名（IDOR 多账号交叉验证）。空表 = 无身份编制，行为不变。
# 用法：打双账号靶时填两行（如 "recon2": "alice", "deep": "bob"），其余兵留空当无身份观察员；
# credentials 写进各兵 directive（run.sh DIRECTIVE 落档 → messages[1]），attack.py 按 env 分桶 session。
PERSONAS = {}


def _log(msg):
    line = f"[{time.strftime('%F %T')}] {msg}"
    print(line, flush=True)
    with open(os.path.join(SWDIR, "master.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def _slot_running(slot):
    # attack.py 形如 "attack.py <url> 2 slot=web [resume]"；run.sh 是其父壳（timeout + 收尾战报/harvest
    # ~5min）——收尾期 python 已死但 run.sh 在跑，也算在役，别抢发。( |$) 防 recon/web 前缀互撞
    for pat in (rf"attack\.py .*slot={slot}( |$)", rf"run\.sh .*slot={slot}( |$)"):
        r = subprocess.run(["pgrep", "-f", pat], capture_output=True)
        if r.returncode == 0:
            return True
    return False


def _relaunch(slot, model, role, directive):
    key = _KEY_OF.get(slot)
    env = dict(os.environ, ATTACK_AGENT=slot, ATTACK_ROLE=role, ATTACK_SWARM_RPS="6",
               ATTACK_MODEL=model, ENGINE="api", DIRECTIVE=directive)
    if key:
        env["ATTACK_API_KEY"] = key  # 双通道：Popen env 覆盖 api.env 默认（run.sh 的 :- source 不回覆盖显式 env）
    persona = PERSONAS.get(slot, "")
    if persona:
        env["ATTACK_PERSONA"] = persona  # 补丁 95：身份槽——attack.py 分桶 session/指纹掺身份/SYSTEM persona 段
    # 补丁 90：resume 只在断点存在时带——run.sh 对 resume 硬校验 [ -f SESS ] 缺档即拒发（testasp 新靶
    # 首发全灭教训）；断点名镜像 run.sh L42：sess_${ENGINE}_${SLOT}_${NAME}.json，NAME=sed(://|:/.→_)
    name = re.sub(r"https?://", "", TARGET)
    name = re.sub(r"[:/.]", "_", name)
    sess = os.path.join(AIDIR, "run", f"sess_api_{slot}_{name}.json")
    args = ["./run.sh", TARGET, "2", f"slot={slot}"] + (["resume"] if os.path.isfile(sess) else [])
    logf = open(os.path.join(SWDIR, f"{slot}.launch.log"), "ab")
    subprocess.Popen(args, cwd=AIDIR, env=env, stdout=logf, stderr=subprocess.STDOUT,
                     start_new_session=True)
    _kd = f" key=...{key[-4:]}" if key else ""
    _pd = f" persona={persona}" if persona else ""
    _log(f"补发 {slot} (model={model} role={role} directive={directive or '<resume 续跑>'} "
         f"{'resume' if 'resume' in args else '首发'}{_kd}{_pd})")


def main():
    os.makedirs(SWDIR, exist_ok=True)
    _log(f"swarm_master up | 编制 {len(ROSTER)} 兵 | key池 {len(_KEYS)} 通道 "
         f"({', '.join(slot + '→...' + k[-4:] for slot, k in _KEY_OF.items()) or '单key'}) | "
         f"{'persona ' + '/'.join(f'{s}={p}' for s, p in PERSONAS.items()) + ' | ' if PERSONAS else ''}"
         f"扫描 {SCAN_SEC}s | 宽限 {HEART_GRACE}s")
    _boot = True
    while True:
        if _boot:
            _boot = False  # 首轮立即扫：起手就想知道战场态，别白等一个周期
        else:
            time.sleep(SCAN_SEC)
        try:
            g = json.load(open(os.path.join(SWDIR, "graph.json")))
        except FileNotFoundError:
            # 战场未立：无兵在跑 → 全编制首发（15s 落锁间隔）；有兵在跑 → 等它立黑板
            if not any(_slot_running(s) for s in ROSTER):
                _log(f"战场未立（{SWDIR} 无 graph）：全编制首发 {len(ROSTER)} 兵")
                for slot, (model, role, directive) in ROSTER.items():
                    _relaunch(slot, model, role, directive)
                    time.sleep(15)
            continue
        except json.JSONDecodeError:
            continue  # 写入中——下轮再看
        now = time.time()
        for slot, (model, role, directive) in ROSTER.items():
            e = g.get(slot)
            if isinstance(e, dict) and now - float(e.get("ts") or 0) < HEART_GRACE:
                continue        # 心跳新鲜，在役
            if _slot_running(slot):
                continue        # 进程在跑（长 tool 卡心跳），别动——attack.py 侧同理不立碑
            _relaunch(slot, model, role, directive)
            time.sleep(15)      # 落锁间隔：给 run.sh 抢 slot 锁留窗口，防同轮连发挤兑


if __name__ == "__main__":
    main()
