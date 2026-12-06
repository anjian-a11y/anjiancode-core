"""agent_tui.py — llm agent 的终端会话管理器（TUI）。

会话 = 一个子进程 bonsai_agent（--ctl unix socket）：离开会话只回列表，进程与
任务继续跑；再次进入用该会话当前完整上下文（压缩后即压缩后）续跑。
屏：列表 / 对话 / 子菜单 / 进度 / 规则 / 模型 / 模型配置 / 技能 / 技能正文。
ESC 逐级返回，列表层 ESC 弹确认退出（退出=暂停全部会话与命令）。
"""
import codecs, json, os, queue, re, select, shutil, socket, subprocess, sys, threading, time, tty
import unicodedata

AGENT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bonsai_agent.py")
SESS_HOME = os.path.expanduser("~/.bonsai_agent")
MODELS_F = os.path.join(SESS_HOME, "models.json")
RULES_F = os.path.expanduser("~/lrn/.trae/rules/project_rules.md")

C = {"reset": "\x1b[0m", "dim": "\x1b[38;5;244m", "fg": "\x1b[38;5;252m",
     "acc": "\x1b[38;2;110;231;183m", "warn": "\x1b[38;5;221m",
     "err": "\x1b[38;5;203m", "blue": "\x1b[38;5;111m", "rev": "\x1b[7m"}
SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def _cw(ch):
    return 0 if unicodedata.combining(ch) else (2 if unicodedata.east_asian_width(ch) in "WF" else 1)


def vlen(s):
    return sum(_cw(ch) for ch in ANSI.sub("", s))


def cut(s, w):
    out, n, i = [], 0, 0
    while i < len(s):
        m = ANSI.match(s, i)
        if m:
            out.append(m.group())
            i = m.end()
            continue
        ch, c = s[i], _cw(s[i])
        if n + c > w:
            break
        out.append(ch)
        n += c
        i += 1
    return "".join(out)


def wrap(s, w):
    lines, cur, n = [], "", 0
    for ch in s:
        if ch == "\n":
            lines.append(cur)
            cur, n = "", 0
            continue
        c = _cw(ch)
        if n + c > w:
            lines.append(cur)
            cur, n = "", 0
        cur += ch
        n += c
    lines.append(cur)
    return lines


def pad(s, w):
    return s + " " * max(0, w - vlen(s))


# ── 模型配置 ──────────────────────────────────────────────────────────────
def load_models():
    try:
        j = json.load(open(MODELS_F, encoding="utf-8"))
        return j.get("models") if isinstance(j.get("models"), list) else []
    except (OSError, ValueError):
        return []


def save_models(ms):
    os.makedirs(os.path.dirname(MODELS_F), exist_ok=True)
    tmp = MODELS_F + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"models": ms}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, MODELS_F)


# ── 会话子进程控制通道 ────────────────────────────────────────────────────
class Ctl:
    """连子进程的 unix socket：连上前发送排队；事件带会话名进 q 由主线程消费。"""

    def __init__(self, path, q, name):
        self.path, self.q, self.name = path, q, name
        self.lock = threading.Lock()
        self.pend = []
        self.w = None
        threading.Thread(target=self._run, daemon=True).start()

    def _wr(self, obj):
        try:
            self.w.write((json.dumps(obj, ensure_ascii=False) + "\n").encode())
            self.w.flush()
        except OSError:
            self.w = None

    def _run(self):
        end = time.time() + 300  # 冷启动（引擎 ensure/探针）留足
        while time.time() < end:
            if self.w is not None:
                return
            try:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.connect(self.path)
            except OSError:
                time.sleep(0.3)
                continue
            with self.lock:
                self.w = s.makefile("wb")
                for o in self.pend:
                    self._wr(o)
                self.pend.clear()
            try:
                for ln in s.makefile("r", encoding="utf-8", errors="replace"):
                    try:
                        self.q.put(("msg", self.name, json.loads(ln)))
                    except ValueError:
                        pass
            except OSError:
                pass
            with self.lock:
                self.w = None
            return

    def send(self, obj):
        with self.lock:
            if self.w:
                self._wr(obj)
            else:
                self.pend.append(obj)


class Sess:
    def __init__(self, name, ent=None):
        self.name = name
        self.ent = dict(ent or {})
        self.title = self.ent.get("title") or ""
        self.proc = None
        self.log = None
        self.ctl = None
        self.busy = False
        self.status = ""
        self.live = []      # 本轮实时块（user/think/ai/cmd 按到达顺序），收尾后并入 hist
        self.tail = []
        self.ptok = 0
        self.ctot = 0        # 压缩线（ctx 事件回填，缺省用 mod.COMPACT_AT）
        self.tps = 0.0       # 实时 decode 估速（chars/3 口径，0.6s 窗口）
        self.spd_n = 0
        self.spd_t = 0.0
        self.hist = None
        self.resume = {}
        self.blocks = []
        self.spans = {}
        self.expand = set()
        self.scroll = 0
        self.reload_at = 0.0
        self._brief = self.ent.get("first") or ""  # 无 AI 命名时的显示名（首条用户消息）

    @property
    def archived(self):
        return bool(self.ent.get("archived"))

    def label(self):
        return self.title or self._brief or self.name


# ── 主界面 ────────────────────────────────────────────────────────────────
class Tui:
    def __init__(self, cwd, mod, args):
        self.cwd = cwd
        self.mod = mod
        self.args = args
        self.sess = {}
        self.order = []
        self.cursor = 0
        self.screen = "list"
        self.cur = None
        self.inp = ""
        self.ipos = 0
        self.pop = []
        self.pop_i = 0
        self.pop_on = False
        self.sub_i = 0
        self.scroll = 0
        self.msg_text = ""
        self.msg_t = 0.0
        self.t0 = time.time()
        self.quit_ask = False
        self.prompt = None
        self.models = []
        self.model_i = 0
        self.field_i = 0
        self.editing = False
        self.form = {}
        self.skills = []
        self.skill_i = 0
        self.skill_lines = []
        self.show_arch = False
        self.kbuf = ""
        self.cur_row = 0
        self.cur_col = 0
        self.blk_mode = False
        self.blk_i = 0
        self._vspans = {}    # 当前帧可视块跨度（历史块+实时块合并，键为全局块号）
        self._nblk = 0       # 当前帧总块数（历史+实时）
        self._bodylen = 0
        self.sub_from = "list"   # 子菜单来源：Esc 回哪一层（列表进的回列表，会话进的回会话）
        self._frame = ""
        self.dec = codecs.getincrementaldecoder("utf-8")("ignore")
        self.q = queue.Queue()

    # -- 生命周期 --------------------------------------------------------
    def note(self, text):
        self.msg_text, self.msg_t = text, time.time() + 5

    def msgline(self):
        return C["warn"] + self.msg_text + C["reset"] if self.msg_text and time.time() < self.msg_t else ""

    def spin(self):
        return SPIN[int((time.time() - self.t0) * 10) % len(SPIN)]

    def run(self):
        # 初始化在进 alt screen 之前：语料迁移/索引读取可能打印，不能在全屏内污染。
        self.w, self.h = shutil.get_terminal_size((100, 30))
        self.mod._migrate_legacy()
        self.load_sessions()
        self.models = load_models()
        self.seed_models()
        self.ensure_readme()
        if getattr(self.args, "cont", False) and getattr(self.args, "session", None):
            s = self.sess.get(self.args.session)
            if s:
                self.open_conv(s)
        self.fd = sys.stdin.fileno()
        self.saved = tty.tcgetattr(self.fd)
        tty.setraw(self.fd)
        sys.stdout.write("\x1b[?1049h\x1b[?25l\x1b[?2004h")
        sys.stdout.flush()
        try:
            while True:
                self.draw()
                for k in self.keys(0.1):
                    if not self.key(k):
                        return
        finally:
            self.pause_all()
            sys.stdout.write("\x1b[?2004l\x1b[?25h\x1b[?1049l")
            sys.stdout.flush()
            tty.tcsetattr(self.fd, tty.TCSADRAIN, self.saved)

    # -- 会话装载/进程 ----------------------------------------------------
    def load_sessions(self):
        arr = self.mod._slot_index_read(self.cwd)
        for e in arr:
            n = e.get("name")
            if n and n not in self.sess:
                self.sess[n] = Sess(n, e)
        arr.sort(key=lambda e: e.get("t_end", 0), reverse=True)
        self.order = [self.sess[e["name"]] for e in arr if e.get("name") in self.sess]
        for s in self.order:  # 无 AI 命名/无缓存首句：从事件流取首条用户消息当显示名
            if not s.title and not s._brief:
                s._brief = self._first_snippet(s)

    def _first_snippet(self, s):
        try:
            with open(self.evpath(s), encoding="utf-8", errors="replace") as f:
                for i, ln in enumerate(f):
                    if i > 400:
                        break
                    if '"kind": "user"' not in ln:
                        continue
                    try:
                        ev = json.loads(ln)
                    except ValueError:
                        continue
                    if ev.get("kind") == "user":
                        c = self.mod._strip_inject(str(ev.get("payload", {}).get("content", "")))
                        return re.sub(r"\s+", " ", c).strip()[:26]
        except OSError:
            pass
        return ""

    def ensure_live(self, s):
        if s.proc is not None and s.proc.poll() is None:
            return True
        evp = os.path.join(self.mod._slot_dir(self.cwd), s.name + ".events.jsonl")
        resume = os.path.exists(evp)
        sock = "/tmp/anji_tui_%s.sock" % re.sub(r"[^\w.-]", "_", s.name)[:40]
        try:
            os.unlink(sock)
        except OSError:
            pass
        env = os.environ.copy()
        for k in ("BONSAI_CHILD", "BONSAI_LAST", "BONSAI_NO_PUSH"):
            env.pop(k, None)
        env.update(PYTHONUNBUFFERED="1", BONSAI_CTL_SOCK=sock, BONSAI_NO_PUSH="1")
        m = s.ent.get("model")
        if m:
            mm = next((x for x in self.models if x.get("name") == m), None)
            if mm:
                env["AGT_BASE"] = str(mm.get("base", ""))
                env["AGT_MODEL"] = str(mm.get("model", ""))
                env["AGT_KEY"] = str(mm.get("key", ""))
                if mm.get("compact_at"):
                    env["AGT_COMPACT_AT"] = str(mm["compact_at"])
        cmd = [sys.executable, AGENT, "-w", self.cwd, "--session", s.name, "--ctl"]
        if resume:
            cmd.append("-c")
        logp = "/tmp/anji_tui_%s.log" % re.sub(r"[^\w.-]", "_", s.name)[:40]
        try:
            s.log = open(logp, "ab")
            s.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=s.log,
                                      stderr=subprocess.STDOUT, cwd=self.cwd, env=env,
                                      start_new_session=True)
        except OSError as e:
            self.note("子进程启动失败：%s" % e)
            return False
        s.ctl = Ctl(sock, self.q, s.name)
        return True

    def pause_all(self):
        for s in self.sess.values():
            if s.proc is None or s.proc.poll() is not None:
                continue
            if s.ctl:
                s.ctl.send({"type": "interrupt"})
        time.sleep(0.3)
        for s in self.sess.values():
            if s.proc is None or s.proc.poll() is not None:
                continue
            s.proc.terminate()
        for s in self.sess.values():
            if s.proc is None:
                continue
            try:
                s.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                s.proc.kill()
            if s.log:
                s.log.close()

    # -- 事件 --------------------------------------------------------------
    def drain(self):
        while True:
            try:
                kind, name, j = self.q.get_nowait()
            except queue.Empty:
                return
            if kind != "msg":
                continue
            s = self.sess.get(name)
            if s is None:
                continue
            t = j.get("type")
            if t == "think":
                d = str(j.get("delta") or "")
                if d:
                    if not (s.live and s.live[-1]["k"] == "think" and not s.live[-1].get("done")):
                        s.live.append({"k": "think", "text": ""})
                    b = s.live[-1]
                    b["text"] = (b["text"] + d)[-300000:]   # 实时 think 保留全量（字数不再卡 6000）
                    s.spd_n += len(d)
                elif j.get("turn_end") and s.live and s.live[-1]["k"] == "think":
                    s.live[-1]["done"] = True
            elif t == "reply":
                d = str(j.get("delta") or "")
                if d:
                    if not (s.live and s.live[-1]["k"] == "ai" and not s.live[-1].get("done")):
                        s.live.append({"k": "ai", "text": ""})
                    b = s.live[-1]
                    b["text"] = (b["text"] + d)[-12000:]
                    s.spd_n += len(d)
                elif j.get("turn_end") and s.live and s.live[-1]["k"] == "ai":
                    s.live[-1]["done"] = True
            elif t == "ctx":
                p = j.get("parsed") or {}
                if p.get("ptok"):
                    s.ptok = int(p["ptok"])
                if p.get("compact_at"):
                    s.ctot = int(p["compact_at"])
            elif t == "tool":
                s.live.append({"k": "cmd", "name": str(j.get("name") or "?"),
                               "head": str(j.get("cmd") or j.get("path") or "")[:70],
                               "fb": str(j.get("out") or "").strip()[-300:],
                               "rc": j.get("rc")})
            elif t == "turn":
                if j.get("state") == "start":
                    s.busy, s.status = True, "运行中"
                else:
                    s.busy = False
                    s.reload_at = time.time() + 0.6
            elif t == "state":
                s.busy = False
                s.status = "空闲" + ("（%s）" % j.get("exit_reason") if j.get("exit_reason") else "")
                s.reload_at = time.time() + 0.3
            elif t == "title":
                s.title = str(j.get("title") or "") or s.title
                s.ent["title"] = s.title
            elif t == "judge":
                s.tail.append("判官 %s %s" % ("过" if j.get("ok") else "否",
                                             str(j.get("reason", ""))[:60]))
                s.tail = s.tail[-30:]
            elif t == "model":
                s.status = "模型 → %s" % j.get("model", "?")
            elif t == "err":
                s.tail.append("错误 %s" % str(j.get("what", ""))[:60])
            if len(s.live) > 160:      # 长回合防实时块无限长（渲染每帧重算）
                del s.live[:-120]

    def tick_procs(self):
        for s in self.sess.values():
            if s.proc is not None and s.proc.poll() is not None:
                s.busy = False
                s.status = "已退出（rc=%s）" % s.proc.returncode
                if s.log:
                    s.log.close()
                    s.log = None
                s.proc = None
                s.ctl = None
                s.reload_at = 0
            if s.reload_at and time.time() >= s.reload_at:
                s.reload_at = 0
                self.reload(s)

    # -- 会话读盘 ----------------------------------------------------------
    def evpath(self, s):
        return os.path.join(self.mod._slot_dir(self.cwd), s.name + ".events.jsonl")

    def _resume(self, s, evs, meta):
        """从事件流恢复「上次任务状态」：在哪打断 / 做到哪 / 上次 AI 说了什么。"""
        r = {"status": "未开始", "user": "", "ai": "", "plan": "", "ptok": meta.get("ptok", 0)}
        pend = str(meta.get("pending", "") or "")
        lu = next((e for e in reversed(evs) if e.get("kind") == "user"), None)
        la = next((e for e in reversed(evs) if e.get("kind") == "assistant"), None)
        last_err = bool(evs) and evs[-1].get("kind") == "err"
        if lu:
            r["user"] = self.mod._strip_inject(str(lu.get("payload", {}).get("content", "")))[:160].replace("\n", " ")
        if la:
            r["ai"] = str(la.get("payload", {}).get("content", ""))[:220].replace("\n", " ")
        if pend:
            r["status"] = "被打断 · think 断点 %d 字待续" % len(pend)
        elif last_err:
            r["status"] = "上次异常/打断（无 think 断点）"
        elif la:
            r["status"] = "已收尾"
        pf = os.path.join(self.mod._slot_dir(self.cwd), s.name + ".plan.md")
        if not os.path.exists(pf):
            pf = os.path.join(self.mod._slot_dir(self.cwd), "plan.md")  # 旧格式回落
        try:
            if os.path.exists(pf):
                ls = [l.strip() for l in open(pf, encoding="utf-8", errors="replace")
                      .read().splitlines() if l.strip()]
                r["plan"] = (next((l for l in ls if not l.startswith("#")), ls[0] if ls else ""))[:100]
        except OSError:
            pass
        return r

    def _cmd_head(self, k, p):
        """命令块标题：下面展示的是"每一轮指令发起"。"""
        if k == "bash":
            return "$ " + str(p.get("cmd", ""))
        if k in ("edit", "file"):
            return str(p.get("path", ""))
        if k == "delegate":
            return str(p.get("task", ""))
        return str(p.get("tool") or p.get("cmd") or "")

    def _blocks(self, evs):
        """事件流 → 可折叠块：user / ai / think / cmd(指令+反馈) / obs。"""
        bl = []
        for e in evs:
            k, p, seq = e.get("kind"), (e.get("payload") or {}), e.get("seq")
            if k == "user":
                bl.append({"k": "user", "seq": seq,
                           "text": self.mod._strip_inject(str(p.get("content", "")))})
            elif k == "assistant":
                t = str(p.get("content", ""))
                if t.strip():
                    bl.append({"k": "ai", "seq": seq, "text": t})
            elif k == "think":
                t = str(p.get("text", ""))
                if t.strip():
                    bl.append({"k": "think", "seq": seq, "text": t})
            elif k in ("bash", "tool", "edit", "file", "delegate"):
                bl.append({"k": "cmd", "seq": seq, "name": k, "head": self._cmd_head(k, p),
                           "fb": str(p.get("out_tail", "") or "")})
            elif k == "obs":
                c = str(p.get("content", ""))
                if c.startswith("执行结果：") and "\n" in c:
                    c = c.split("\n", 1)[1]
                if bl and bl[-1]["k"] == "cmd" and not bl[-1]["fb"]:
                    bl[-1]["fb"] = c          # 指令反馈挂到对应命令块
                else:
                    bl.append({"k": "obs", "seq": seq, "text": c})
        return bl

    def _render(self, s, blocks):
        """块 → (行, 块行跨度)。think/cmd 默认折叠（标题 ▸），r 展开 ▾、e 收起。"""
        w, lines, spans = self.w, [], {}
        for bi, b in enumerate(blocks):
            start = len(lines)
            k = b["k"]
            if k == "user":
                for i, ln in enumerate(wrap(b["text"], w - 8)):
                    lines.append((C["acc"] if i == 0 else "   ")
                                 + ("你> " if i == 0 else "    ") + ln + C["reset"])
            elif k == "ai":
                for i, ln in enumerate(wrap(b["text"], w - 8)):
                    lines.append(C["fg"] + ("ai> " if i == 0 else "    ") + ln + C["reset"])
            elif k == "obs":
                for ln in wrap(b["text"], w - 8)[:12]:
                    lines.append(C["dim"] + "   ⚙ " + ln + C["reset"])
            elif k == "think":
                exp = ("t", b["seq"]) in s.expand
                lines.append(C["blue"] + "  think " + ("▾" if exp else "▸")
                             + " (%d字)" % len(b["text"]) + C["dim"]
                             + ("" if exp else "  r展开/e收起") + C["reset"])
                if exp:
                    for ln in wrap(b["text"], w - 10)[:4000]:
                        lines.append(C["dim"] + "    " + ln + C["reset"])
            elif k == "cmd":
                exp = ("c", b["seq"]) in s.expand
                lines.append(C["warn"] + "  " + b["name"] + " " + ("▾" if exp else "▸")
                             + " " + cut(b["head"], w - 16) + C["reset"])
                if exp and b.get("fb"):
                    for ln in wrap(b["fb"], w - 10)[:200]:
                        lines.append(C["dim"] + "    " + ln + C["reset"])
            if len(lines) > start:
                spans[bi] = (start, len(lines))
        return lines, spans

    def reload(self, s):
        evs, meta = self.mod.load_events(self.evpath(s))
        s.ptok = meta.get("ptok", 0) or s.ptok
        s.resume = self._resume(s, evs, meta)
        for e in self.mod._slot_index_read(self.cwd):
            if e.get("name") == s.name:
                s.ent.update(e)
        s.title = s.ent.get("title") or s.title
        s.blocks = self._blocks(evs)
        if not s.busy:               # 跑任务中保留实时块（Tab 展开不能把流式内容抹掉）
            s.expand = {k for k in s.expand if k[0] not in ("lt", "lc")}
            s.live = []
        self.rerender(s)

    def rerender(self, s):
        """只按 s.blocks 重绘历史（不读盘、不动实时块）——块展开/收起走这里。"""
        lines, spans = self._render(s, s.blocks)
        r = s.resume or {}
        if r.get("user") or r.get("ai"):
            lines.append("")
            lines.append(C["warn"] + "── 上次状态 ──" + C["reset"])
            lines.append(C["dim"] + " 状态：%s · 轮次 %s" % (r.get("status", ""), s.ent.get("turns", 0)) + C["reset"])
            if r.get("user"):
                lines.append(C["dim"] + " 上次任务：" + cut(r["user"], self.w - 14) + C["reset"])
            if r.get("ai"):
                lines.append(C["dim"] + " 上次 AI：" + cut(r["ai"], self.w - 14) + C["reset"])
            if r.get("plan"):
                lines.append(C["dim"] + " 计划：" + cut(r["plan"], self.w - 12) + C["reset"])
        if len(lines) > 6000:                      # 截头保尾，块跨度同步平移
            drop = len(lines) - 6000
            lines = lines[drop:]
            spans = {b: (max(0, a - drop), c - drop) for b, (a, c) in spans.items() if c - drop > 0}
        s.spans = spans
        s.hist = lines
        s.scroll = 0

    # -- 键 ------------------------------------------------------------------
    def keys(self, timeout):
        try:
            r, _, _ = select.select([0], [], [], timeout)
        except OSError:
            return []
        if not r:
            return []
        try:
            b = os.read(0, 4096)
        except OSError:
            return []
        self.kbuf += self.dec.decode(b, final=False)
        out = []
        while self.kbuf:
            k, rest = self.one_key(self.kbuf)
            if k is None:
                break
            self.kbuf, out = rest, out + [k]
        return out

    def one_key(self, b):
        if b.startswith("\x1b[200~"):
            i = b.find("\x1b[201~")
            return None if i < 0 else (("PASTE", b[6:i]), b[i + 6:])
        if b.startswith("\x1b["):
            m = re.match(r"\x1b\[([0-9;]*)([A-Za-z~])", b)
            if not m:
                return None
            key = {"A": "UP", "B": "DOWN", "C": "RIGHT", "D": "LEFT",
                   "H": "HOME", "F": "END", "~": {"3": "DEL", "5": "PGUP", "6": "PGDN"}.get(m.group(1))}.get(m.group(2))
            return (key or "", b[m.end():])
        if b.startswith("\x1bO"):
            key = {"A": "UP", "B": "DOWN", "C": "RIGHT", "D": "LEFT"}.get(b[2:3])
            return None if key is None else (key, b[2:])
        ch = b[0]
        rest = b[1:]
        if ch == "\x1b":
            return ("ESC", rest)
        if ch in "\r\n":
            return ("ENTER", rest)
        if ch in "\x7f\x08":
            return ("BS", rest)
        if ch == "\x03":
            return ("CTRL_C", rest)
        if ch == "\x04":
            return ("CTRL_D", rest)
        if ch == "\t":
            return ("TAB", rest)
        return (("CH", ch), rest)

    def key(self, k):
        if isinstance(k, tuple) and k[0] == "PASTE":
            if self.screen == "conv" and not self.quit_ask and not self.prompt:
                self.inp = self.inp[:self.ipos] + k[1] + self.inp[self.ipos:]
                self.ipos += len(k[1])
            return True
        name = k[0] if isinstance(k, tuple) else k
        ch = k[1] if isinstance(k, tuple) else ""
        if self.quit_ask:
            if name in ("CH",) and ch.lower() == "y":
                return False
            if name in ("ESC", "ENTER") or (name == "CH" and ch.lower() == "n"):
                self.quit_ask = False
            return True
        if self.prompt:
            p = self.prompt
            if name == "ESC":
                self.prompt = None
            elif name == "ENTER":
                self.prompt = None
                p["cb"](p["buf"])
            elif name == "BS":
                p["buf"] = p["buf"][:-1]
            elif name == "CH":
                p["buf"] += ch
            return True
        return getattr(self, "k_" + self.screen, self.k_conv)(name, ch)

    # -- 键：列表 ----------------------------------------------------------
    def items(self):
        vis = [s for s in self.order if self.show_arch or not s.archived]
        return [None] + vis

    def k_list(self, name, ch):
        it = self.items()
        if name == "UP":
            self.cursor = max(0, self.cursor - 1)
        elif name == "DOWN":
            self.cursor = min(len(it) - 1, self.cursor + 1)
        elif name == "PGUP":
            self.cursor = max(0, self.cursor - 10)
        elif name == "PGDN":
            self.cursor = min(len(it) - 1, self.cursor + 10)
        elif name == "ENTER":
            if it:
                self.enter(it[self.cursor])
                self.cursor = min(self.cursor, len(self.items()) - 1)
        elif name == "RIGHT":
            if it and self.cursor > 0:
                self.cur = it[self.cursor]
                self.sub_i = 0
                self.sub_from = "list"
                self.screen = "sub"
        elif name == "CH" and ch == "n":
            self.new_session()
        elif name == "CH" and ch == "a":
            self.show_arch = not self.show_arch
            self.cursor = 0
            self.note("显示归档" if self.show_arch else "隐藏归档")
        elif name == "CTRL_C":
            self.quit_ask = True
        elif name == "ESC":
            self.quit_ask = True
        return True

    def enter(self, s):
        if s is None:
            self.new_session()
            return
        self.open_conv(s)

    def new_session(self):
        name = time.strftime("s%m%d-%H%M%S")
        s = Sess(name)
        s.hist = []
        self.sess[name] = s
        self.order.insert(0, s)
        self.open_conv(s)
        self.note("新会话：发第一条消息后由模型命名")

    def open_conv(self, s):
        self.cur = s
        self.screen = "conv"
        self.inp, self.ipos = "", 0
        self.pop_on = False
        if not s.ent.get("turns"):
            s.hist = s.hist or []
        else:
            self.reload(s)

    # -- 键：对话 ----------------------------------------------------------
    def k_conv(self, name, ch):
        if self.blk_mode:
            return self.k_blk(name, ch)
        if name == "ESC":
            if self.pop_on:
                self.pop_on = False
                return True
            self.screen = "list"
            self.inp, self.ipos = "", 0
            return True
        if name == "CTRL_C":
            s = self.cur
            if s.busy and s.ctl:
                s.ctl.send({"type": "interrupt"})
                self.note("已中断当前任务（会话保留；Esc 返回列表）")
            elif s.busy:
                self.note("任务运行中，暂无控制通道可中断")
            else:
                self.note("Ctrl+C 不退出：空闲无任务可中断（Esc 返回列表）")
            return True
        if name == "RIGHT":
            if self.inp:
                self.ipos = len(self.inp)
                return True
            self.open_sub()
            return True
        if name == "LEFT":
            self.ipos = max(0, self.ipos - 1)
            return True
        if name == "HOME":
            self.ipos = 0
            return True
        if name == "END":
            self.ipos = len(self.inp)
            return True
        if name == "UP":
            if self.pop_on:
                self.pop_i = max(0, self.pop_i - 1)
            else:
                self.cur.scroll += 3
            return True
        if name == "DOWN":
            if self.pop_on:
                self.pop_i = min(len(self.pop) - 1, self.pop_i + 1)
            else:
                self.cur.scroll = max(0, self.cur.scroll - 3)
            return True
        if name == "PGUP":
            self.cur.scroll += 12
            return True
        if name == "PGDN":
            self.cur.scroll = max(0, self.cur.scroll - 12)
            return True
        if name == "TAB":
            if self.pop_on and self.pop:
                self.accept_pop()
            else:
                self.blk_mode = True
                self.blk_i = self._nearest_block()
                self.note("块选择：↑↓ 切换 · Enter/r 展开 · e 收起 · Esc 退出")
            return True
        if name == "BS":
            if self.ipos > 0:
                self.inp = self.inp[:self.ipos - 1] + self.inp[self.ipos:]
                self.ipos -= 1
            self.upd_pop()
            return True
        if name == "DEL":
            self.inp = self.inp[:self.ipos] + self.inp[self.ipos + 1:]
            self.upd_pop()
            return True
        if name == "ENTER":
            if self.pop_on and self.pop:
                self.accept_pop()
            else:
                self.send_input()
            return True
        if name == "CH":
            self.inp = self.inp[:self.ipos] + ch + self.inp[self.ipos:]
            self.ipos += 1
            self.upd_pop()
            return True
        return True

    # -- 块选择模式（Tab 进入；↑↓ 切换块 + 视角跟随；r/e/Enter 作用于选中块）----
    def _nearest_block(self):
        s = self.cur
        if not self._vspans:
            return 0
        center = max(0, self._bodylen - s.scroll - 5)
        best, bd = 0, 1 << 30
        for i in sorted(self._vspans):
            sp = self._vspans[i]
            d = 0 if sp[0] <= center < sp[1] else min(abs(sp[0] - center), abs(sp[1] - center))
            if d < bd:
                bd, best = d, i
        return best

    def k_blk(self, name, ch):
        n = self._nblk
        if name in ("ESC", "TAB", "CTRL_C"):
            self.blk_mode = False
            self.note("退出块选择")
        elif name in ("UP", "PGUP"):
            self.blk_i = max(0, self.blk_i - 1)
        elif name in ("DOWN", "PGDN"):
            self.blk_i = min(max(0, n - 1), self.blk_i + 1)
        elif name == "HOME":
            self.blk_i = 0
        elif name == "END":
            self.blk_i = max(0, n - 1)
        elif name == "ENTER":
            self.toggle_sel(None)
        elif name == "CH" and ch == "r":
            self.toggle_sel(True)
        elif name == "CH" and ch == "e":
            self.toggle_sel(False)
        return True

    def toggle_sel(self, on):
        s = self.cur
        nb = len(s.blocks)
        if self.blk_i >= nb:                   # 实时块：由 _live_lines 渲染，改 next frame 自然重绘
            j = self.blk_i - nb
            if not (0 <= j < len(s.live)):
                return
            b = s.live[j]
            if b["k"] not in ("think", "cmd"):
                self.note("该块不可折叠（仅 think / 命令块）")
                return
            key = ("lt" if b["k"] == "think" else "lc", id(b))
            want = (key not in s.expand) if on is None else on
            (s.expand.add if want else s.expand.discard)(key)
            return
        if not s.blocks:
            return
        b = s.blocks[max(0, min(len(s.blocks) - 1, self.blk_i))]
        if b["k"] not in ("think", "cmd"):
            self.note("该块不可折叠（仅 think / 命令块）")
            return
        key = ("t" if b["k"] == "think" else "c", b["seq"])
        want = (key not in s.expand) if on is None else on
        if want:
            s.expand.add(key)
        else:
            s.expand.discard(key)
        self.rerender(s)   # 只重绘历史：运行中不碰实时流

    def open_sub(self):
        self.sub_i = 0
        self.sub_from = "conv"
        self.screen = "sub"

    # -- 键：子菜单 --------------------------------------------------------
    SUB = ("归档", "暂停会话内任务", "查看当前进度", "项目规则")

    def k_sub(self, name, ch):
        if name == "ESC":
            self.screen = self.sub_from
        elif name == "UP":
            self.sub_i = max(0, self.sub_i - 1)
        elif name == "DOWN":
            self.sub_i = min(len(self.SUB) - 1, self.sub_i + 1)
        elif name == "ENTER":
            s = self.cur
            if self.sub_i == 0:
                s.ent["archived"] = True
                self.save_index(s)
                self.note("已归档：%s" % s.label())
                self.screen = "list"
            elif self.sub_i == 1:
                if s.ctl and s.busy:
                    s.ctl.send({"type": "interrupt"})
                    self.note("已中断当前任务（会话保留）")
                elif not s.busy:
                    self.note("会话空闲，无任务可中断")
                else:
                    self.note("会话未在跑控制通道")
            elif self.sub_i == 2:
                self.screen = "prog"
                self.scroll = 0
            else:
                self.screen = "rules"
                self.scroll = 0
        return True

    def save_index(self, s):
        arr = self.mod._slot_index_read(self.cwd)
        for e in arr:
            if e.get("name") == s.name:
                e.update(s.ent)
        self.mod._slot_index_write(self.cwd, arr)

    # -- 键：进度/规则/技能正文（滚动） -------------------------------------
    def k_prog(self, name, ch):
        return self.scrollkey(name)

    def k_rules(self, name, ch):
        return self.scrollkey(name)

    def k_skillview(self, name, ch):
        return self.scrollkey(name)

    def scrollkey(self, name):
        if name == "ESC":
            self.screen = "skills" if self.screen == "skillview" else "sub"
        elif name == "UP":
            self.scroll += 1
        elif name == "DOWN":
            self.scroll = max(0, self.scroll - 1)
        elif name == "PGUP":
            self.scroll += 12
        elif name == "PGDN":
            self.scroll = max(0, self.scroll - 12)
        return True

    # -- 键：模型 ----------------------------------------------------------
    def k_models(self, name, ch):
        n = len(self.models) + 1
        if name == "ESC":
            self.screen = "conv"
        elif name == "UP":
            self.model_i = max(0, self.model_i - 1)
        elif name == "DOWN":
            self.model_i = min(n - 1, self.model_i + 1)
        elif name == "ENTER":
            if self.model_i == len(self.models):
                self.form = {"name": "", "base": "", "model": "", "key": "", "ctx": "", "compact_at": ""}
                self.field_i, self.editing = 0, False
                self.screen = "modeladd"
            else:
                m = self.models[self.model_i]
                s = self.cur
                s.ent["model"] = m.get("name")
                s.status = "模型 → %s" % m.get("name")
                if s.ctl:
                    s.ctl.send({"type": "model", "base": m.get("base"),
                                "model": m.get("model"), "key": m.get("key"),
                                "ctx": m.get("ctx"), "compact_at": m.get("compact_at")})
                self.save_index(s)
                self.note("模型已切到 %s（下一请求生效）" % m.get("name"))
                self.screen = "conv"
        return True

    FIELDS = ("name", "base", "model", "key", "ctx", "compact_at")

    def k_modeladd(self, name, ch):
        if self.editing:
            f = self.FIELDS[self.field_i]
            if name == "ESC":
                self.editing = False
            elif name == "ENTER":
                self.editing = False
            elif name == "BS":
                self.form[f] = self.form[f][:-1]
            elif name == "CH":
                self.form[f] += ch
            return True
        if name == "ESC":
            self.screen = "models"
        elif name == "UP":
            self.field_i = max(0, self.field_i - 1)
        elif name == "DOWN":
            self.field_i = min(len(self.FIELDS) - 1, self.field_i + 1)
        elif name == "ENTER":
            self.editing = True
        elif name == "CH" and ch == "s":
            f = self.form
            if not (f["name"] and f["base"] and f["model"]):
                self.note("至少填 name / base / model")
                return True
            ms = [m for m in self.models if m.get("name") != f["name"]]
            ms.append({"name": f["name"], "base": f["base"], "model": f["model"],
                       "key": f["key"],
                       "ctx": int(f["ctx"]) if f["ctx"].isdigit() else 0,
                       "compact_at": int(f["compact_at"]) if f["compact_at"].isdigit() else 0})
            self.models = ms
            save_models(ms)
            self.model_i = 0
            self.screen = "models"
            self.note("模型已保存：%s" % f["name"])
        return True

    # -- 键：技能 ----------------------------------------------------------
    def load_skills(self):
        self.skills = []
        try:
            names = sorted(os.listdir(self.mod.SKILL_DIR))
        except OSError:
            names = []
        for n in names:
            if not n.endswith(".md") or n in ("README.md",):
                continue
            p = os.path.join(self.mod.SKILL_DIR, n)
            try:
                body = open(p, encoding="utf-8", errors="replace").read(4000)
            except OSError:
                body = ""
            desc = next((l.strip() for l in body.splitlines()[1:] if l.strip()), "")
            self.skills.append({"stem": n[:-3], "path": p, "desc": desc[:70]})

    def k_skills(self, name, ch):
        if name == "ESC":
            self.screen = "conv"
        elif name == "UP":
            self.skill_i = max(0, self.skill_i - 1)
        elif name == "DOWN":
            self.skill_i = min(max(0, len(self.skills) - 1), self.skill_i + 1)
        elif name == "ENTER":
            if self.skills:
                self.open_skill(self.skills[self.skill_i])
        elif name == "CH" and ch == "n":
            self.prompt = {"label": "新 skill 名（英文/短横线）", "buf": "", "cb": self.new_skill}
        return True

    def new_skill(self, nm):
        nm = re.sub(r"[^\w.-]+", "-", nm.strip())
        if not nm:
            return
        p = os.path.join(self.mod.SKILL_DIR, nm + ".md")
        if os.path.exists(p):
            self.note("已存在：%s" % p)
            return
        with open(p, "w", encoding="utf-8") as f:
            f.write("# %s\n一句话描述这个 skill 什么时候用。\n\n## 步骤\n- \n" % nm)
        self.load_skills()
        self.note("已建 %s（编辑它，agent 也能自己写）" % p)

    def open_skill(self, sk):
        try:
            self.skill_lines = open(sk["path"], encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            self.skill_lines = ["（读不到 %s）" % sk["path"]]
        self.scroll = 0
        self.screen = "skillview"

    def ensure_readme(self):
        d = self.mod.SKILL_DIR
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "README.md")
        if os.path.exists(p):
            return
        with open(p, "w", encoding="utf-8") as f:
            f.write("# agent_skills\n\n"
                    "每个 skill 一个 .md 文件：首行 `# 名称`，第二行一句话描述（何时用），"
                    "其后写步骤/要点/命令。\n"
                    "agent 可直接读写本目录（新增或修改 .md 即生效）；TUI 的 `/` 菜单会列出这里的技能，"
                    "`./` 进入技能管理界面。\n")

    # -- 补全 --------------------------------------------------------------
    def upd_pop(self):
        t = self.inp
        items = []
        if t.startswith("/"):
            q = t[1:]
            head = [("/goal ", "以 goal 框架跑本条（同会话上下文）"),
                    ("/goal", "下一次消息用 goal 框架"),
                    ("/skills", "进入 skill 管理（同 ./）")]
            use_hint = ("/use ", "调用技能：/use 名 任务…（名后空格可过滤）")
            if q.startswith("use "):
                sub = q[4:].strip().lower()
                if sub:  # 只有明确带过滤词才列具体技能，避免 /use 刷屏
                    if not self.skills:
                        self.load_skills()
                    items = [("/use " + sk["stem"] + " ", sk["desc"] or sk["stem"])
                             for sk in self.skills if sub in sk["stem"].lower()]
                else:
                    items = [use_hint]
            elif q and "use".startswith(q):
                items = [use_hint]
            else:
                items = [h for h in head if h[0].lstrip("/").startswith(q)]
                if not q:
                    items.append(use_hint)
        elif t.startswith("."):
            items = [(x, d) for x, d in ((".model", "切换/添加模型"),
                                         (".help", "快捷键说明"),
                                         ("./", "进入 skill 管理")) if x.startswith(t)]
        self.pop = items[:6]
        self.pop_on = bool(self.pop) and not any(i[0] == t for i in self.pop)
        self.pop_i = min(self.pop_i, max(0, len(self.pop) - 1))

    def accept_pop(self):
        it = self.pop[self.pop_i]
        self.inp = it[0]
        self.ipos = len(self.inp)
        self.pop_on = False
        if not it[0].endswith(" "):
            self.send_input()

    # -- 发送 --------------------------------------------------------------
    def send_input(self):
        t = self.inp.strip()
        self.inp, self.ipos, self.pop_on = "", 0, False
        if not t:
            return
        if t in (".", "/"):
            self.note("命令前缀：. 模型 · / 技能/goal")
            return
        s = self.cur
        if t in (".model", ".models"):
            self.models = load_models()
            self.seed_models()
            self.model_i = 0
            self.screen = "models"
            return
        if t in ("./", ".skill", "/skills"):
            self.load_skills()
            self.skill_i = 0
            self.screen = "skills"
            return
        if t == ".help":
            self.note("Esc 返回 · → 子菜单 · ↑↓ 滚动 · Ctrl+C 不退出 · / 技能 · . 模型")
            return
        goal = False
        if t == "/goal":
            s.ent["_goal_next"] = True
            self.note("下一次消息用 goal 框架")
            return
        if t.startswith("/goal "):
            goal, t = True, t[6:].strip()
        elif t.startswith("/use "):
            rest = t[5:].strip()
            stem, _, tail = rest.partition(" ")
            sk = next((x for x in self.skills if x["stem"] == stem), None)
            if sk is None:
                self.note("没有这个 skill：%s" % stem)
                return
            try:
                body = open(sk["path"], encoding="utf-8", errors="replace").read(1500)
            except OSError:
                body = ""
            t = ("[skill] %s（%s）\n%s\n\n按这个 skill 的做法执行。我的任务：%s"
                 % (stem, sk["path"], body, tail or "按上面的 skill 做"))
        if s.ent.pop("_goal_next", False):
            goal = True
        if not t:
            return
        if not self.ensure_live(s):
            self.inp = t
            self.ipos = len(t)
            return
        s.ctl.send({"type": "task", "text": t, "goal": goal})
        s.busy, s.status = True, "运行中"
        s.live = [{"k": "user", "text": t}]   # 用户块立刻进流，后续 think/命令块把它顶上去
        s.scroll = 0
        if goal:
            self.note("goal 框架已发车")

    def seed_models(self):
        """确保当前环境档在 models.json 里（首次运行 / 换档后自动补）。"""
        base = re.sub(r"/v1/chat/completions$", "", self.mod.URL)
        name = self.mod.MODEL or "current"
        if any(m.get("name") == name for m in self.models):
            return
        self.models.append({"name": name, "base": base, "model": self.mod.MODEL,
                            "key": self.mod.AGT_KEY, "ctx": 0,
                            "compact_at": self.mod.COMPACT_AT})
        try:
            save_models(self.models)
        except OSError:
            pass

    # -- 绘制 --------------------------------------------------------------
    def _spd_tick(self):
        """实时 decode 估速：think+正文增量字数 / 3（仓内 token 估算同口径）/ 0.6s 窗口。"""
        s = self.cur
        if s is None:
            return
        now = time.time()
        if not s.busy:
            s.tps, s.spd_n, s.spd_t = 0.0, 0, 0.0
            return
        if not s.spd_t:
            s.spd_t = now
            return
        el = now - s.spd_t
        if el >= 0.6:
            s.tps = s.spd_n / 3.0 / el
            s.spd_n, s.spd_t = 0, now

    def draw(self):
        self.tick_procs()
        self.drain()
        self._spd_tick()
        w, h = shutil.get_terminal_size((100, 30))
        self.w, self.h = w, h
        if w < 56 or h < 12:
            self.put([C["err"] + "终端太小（至少 56x12）" + C["reset"]])
            return
        self.cur_row = 0
        lines = getattr(self, "scr_" + self.screen)()
        extra = (1 if self.prompt else 0) + (1 if self.quit_ask else 0)
        lines = lines[:h - extra]
        if self.quit_ask:
            lines.append(C["err"] + " 确认退出 agent？退出将暂停全部会话与命令（y / N）" + C["reset"])
        if self.prompt:
            lines.append(C["acc"] + " " + self.prompt["label"] + ": " + self.prompt["buf"] + "▏" + C["reset"])
            self.cur_row = len(lines)
            self.cur_col = min(w, 2 + vlen(self.prompt["label"]) + 2 + vlen(self.prompt["buf"]) + 1)
        lines += [""] * (h - len(lines))
        # 把终端真实光标定位到输入行插入点：输入法(IME)预编辑才会跟在这里而不是屏幕最底部
        cur = ("\x1b[%d;%dH\x1b[?25h" % (min(self.cur_row, h), self.cur_col)) if self.cur_row else "\x1b[?25l"
        self.put(lines, cur)

    def put(self, lines, cur="\x1b[?25l"):
        """逐行绝对定位重绘：整行打满 w 列时若用 \\r\\n 续行，终端会先自动换行再下移，
        插出一行空白把后续内容顶下去，底下的旧帧残影看起来就是「重复行 + 滚动闪烁」。
        改用 [r;1H 定位 + EL 清行，不产生自动换行。"""
        out = ["\x1b[H"]
        for i, l in enumerate(lines[:self.h], 1):
            out.append("\x1b[%d;1H" % i)
            out.append(cut(l, self.w))
            out.append("\x1b[K")
        out.append("\x1b[J")
        out.append(cur)
        frame = "".join(out)
        if frame == self._frame:      # 屏内容没变不重绘，消掉空闲期的整屏闪烁
            return
        self._frame = frame
        sys.stdout.write(frame)
        sys.stdout.flush()

    def hour(self, ts):
        return time.strftime("%m-%d %H:%M", time.localtime(ts or 0))

    def scr_list(self):
        s = [C["acc"] + "anjiancode" + C["reset"] + C["dim"] + " · 会话 · " + self.cwd
             + C["reset"], ""]
        it = self.items()
        for i, x in enumerate(it):
            sel = i == self.cursor
            if x is None:
                line = "  ＋ 新建会话"
                s.append((C["acc"] if sel else C["dim"]) + ("▸ " if sel else "  ") + line + C["reset"])
                continue
            sp = (C["acc"] + self.spin() + C["reset"]) if x.busy else C["dim"] + "○" + C["reset"]
            tag = C["dim"] + " 归档" + C["reset"] if x.archived else ""
            meta = "%s轮 · %s" % (x.ent.get("turns", 0), self.hour(x.ent.get("t_end")))
            left = " %s %s%s" % (sp, x.label(), tag)
            line = ("\x1b[7m" if sel else "") + left + " " * max(1, self.w - vlen(left) - vlen(meta) - 2) + C["dim"] + meta + C["reset"]
            s.append(line)
        live = sum(1 for x in self.order if x.busy)
        s.append("")
        s.append(C["dim"] + " 运行中 %d · 共 %d · %s"
                 % (live, len(self.order), "显示归档" if self.show_arch else "隐藏归档") + C["reset"])
        if self.msgline():
            s.append(" " + self.msgline())
        s.append("")
        s.append(C["dim"] + " ↑↓ 选择 · Enter 进入 · → 操作 · n 新建 · a 归档 · Esc 退出" + C["reset"])
        return s

    def _live_lines(self, s):
        """本轮实时块按到达顺序渲染：用户 → think → 指令 → AI。
        返回 (行, 块跨度)；think/cmd 与历史块一样可 Tab 选中、r/e 展开收起。"""
        w, out, spans = self.w, [], {}
        for j, b in enumerate(s.live):
            start = len(out)
            k = b["k"]
            if k == "user":
                for i, ln in enumerate(wrap(b["text"], w - 8)):
                    out.append((C["acc"] if i == 0 else "") + ("你> " if i == 0 else "    ")
                               + ln + C["reset"])
            elif k == "think":
                t = b["text"]
                if not t.strip():
                    continue
                exp = ("lt", id(b)) in s.expand
                out.append(C["blue"] + "  think " + ("▾" if exp else "▸")
                           + " (%d字)" % len(t) + C["dim"]
                           + ("" if exp else "  r展开/e收起") + C["reset"])
                if exp:
                    body = wrap(t, w - 10)[-4000:]      # 展开看全量（极端长 thinking 保尾 4000 行）
                else:
                    body = wrap(t[-1200:], w - 10)[-4:]  # 折叠时只留尾部 4 行速览
                out += [C["dim"] + "    " + ln + C["reset"] for ln in body]
            elif k == "ai":
                for i, ln in enumerate(wrap(b["text"][-4000:], w - 8)):
                    out.append(C["fg"] + ("ai> " if i == 0 else "    ") + ln + C["reset"])
            elif k == "cmd":
                exp = ("lc", id(b)) in s.expand
                out.append(C["warn"] + "  " + b["name"] + " " + ("▾" if exp else "▸") + " "
                           + cut(b["head"], w - 16)
                           + ("" if b.get("rc") in (None, 0) else " rc=%s" % b["rc"]) + C["reset"])
                if b.get("fb"):
                    fbl = wrap(b["fb"], w - 10)
                    out += [C["dim"] + "    " + ln + C["reset"]
                            for ln in (fbl if exp else fbl[-2:])]
            spans[j] = (start, len(out))
        return out, spans

    def scr_conv(self):
        s = self.cur
        tot = s.ctot or getattr(self.mod, "COMPACT_AT", 0) or 0
        pct = int(s.ptok * 100 / tot) if (tot and s.ptok) else 0
        ctxs = ("ctx %.1fk/%.0fk %d%%" % (s.ptok / 1000, tot / 1000, pct)) if (s.ptok and tot) else "ctx -"
        dec = (" · dec ~%d t/s" % s.tps) if (s.busy and s.tps >= 1) else ""
        sp = C["acc"] + self.spin() + C["reset"] if s.busy else C["dim"] + "○" + C["reset"]
        model = s.ent.get("model") or self.mod.MODEL
        head = " %s %s %s" % (sp, C["acc"] + s.label() + C["reset"],
                              C["dim"] + "· %s · %s%s · %s"
                              % (model, ctxs, dec, s.status or ("运行中" if s.busy else "空闲"))
                              + C["reset"])
        body = []
        if s.hist is None:
            self.reload(s)
        hist = s.hist or []
        live, lsp = self._live_lines(s)
        body = hist + live
        if s.tail:
            body += [C["dim"] + "   ⚙ " + t + C["reset"] for t in s.tail[-6:]]
        # 历史块跨度 + 实时块跨度（平移到 body 坐标系），块号：历史在前、实时在后
        vspans = dict(s.spans)
        off = len(hist)
        for j, (a, c) in lsp.items():
            vspans[len(s.blocks) + j] = (a + off, c + off)
        self._vspans = vspans
        self._nblk = len(s.blocks) + len(s.live)
        self._bodylen = len(body)
        after = 2 if (self.msgline() or self.blk_mode) else 1  # 输入行之后的行数
        room = self.h - 3 - after - (len(self.pop) if self.pop_on else 0)
        room = max(3, room)
        # 块选择：视角跟随选中块
        if self.blk_mode and vspans.get(self.blk_i):
            spb = vspans[self.blk_i]
            total = len(body)
            e0 = total - s.scroll
            if spb[1] > e0:
                s.scroll = max(0, total - spb[1])
            elif spb[0] < e0 - room:
                s.scroll = max(0, total - spb[0] - room)
        end = len(body) - s.scroll
        start = max(0, end - room)
        vis = body[start:end]
        idxs = list(range(start, end))
        pad = room - len(vis)
        vis = [""] * pad + vis
        idxs = [None] * pad + idxs
        if self.blk_mode and vspans.get(self.blk_i):
            spb = vspans[self.blk_i]
            vis = [(C["acc"] + "▌" + C["reset"] + ln)
                   if (ii is not None and spb[0] <= ii < spb[1]) else ln
                   for ln, ii in zip(vis, idxs)]
        lines = [head, C["dim"] + "─" * (self.w - 2) + C["reset"]]
        lines += vis
        if self.pop_on and self.pop:
            for i, (fill, desc) in enumerate(self.pop[:6]):
                sel = i == self.pop_i
                lines.append((C["acc"] if sel else C["dim"]) + ("  ▸ " if sel else "    ") + fill
                             + C["dim"] + "  " + desc + C["reset"])
        prev = self.inp[:self.ipos]
        post = self.inp[self.ipos:]
        if self.ipos < len(self.inp):
            cursor = C["rev"] + post[:1] + C["reset"]
            post = post[1:]
        else:
            cursor = " "
        self.cur_row = 0 if self.blk_mode else len(lines) + 1  # 块选择时隐藏输入光标
        self.cur_col = min(self.w, 3 + vlen(prev))
        lines.append(C["acc"] + "> " + C["reset"] + prev + cursor + post)
        cc = "Ctrl+C 中断" if s.busy else "Ctrl+C 不退出"
        if self.blk_mode:
            lines.append(" " + C["warn"] + "块选择 %d/%d · ↑↓ 切换 · Enter/r 展开 · e 收起 · Esc 退出"
                         % (self.blk_i + 1, self._nblk) + C["reset"])
            lines.append(C["dim"] + " 视角跟随选中块（▌标记）" + C["reset"])
        elif self.msgline():
            lines.append(" " + self.msgline())
            lines.append(C["dim"] + " ↑↓ 滚动 · → 子菜单 · Tab 选块 · Esc 返回 · " + cc + C["reset"])
        else:
            lines.append(C["dim"] + " ↑↓ 滚动 · → 子菜单 · Tab 选块 · Esc 返回 · / 技能 · . 模型 · " + cc + C["reset"])
        return lines

    def scr_sub(self):
        s = self.cur
        lines = [" " + C["acc"] + "会话操作" + C["reset"] + C["dim"] + " · " + s.label()
                 + " · " + ("运行中" if s.busy else "空闲") + C["reset"], ""]
        for i, name in enumerate(self.SUB):
            sel = i == self.sub_i
            lines.append((C["acc"] if sel else C["fg"]) + ("  ▸ " if sel else "    ") + name + C["reset"])
        lines += ["", C["dim"] + " ↑↓ 选择 · Enter 确定 · Esc 返回" + C["reset"]]
        if self.msgline():
            lines.insert(-2, " " + self.msgline())
        return lines

    def scr_prog(self):
        s = self.cur
        lines = [" " + C["acc"] + "进度" + C["reset"] + C["dim"] + " · " + s.label() + C["reset"], ""]
        pct = int(s.ptok * 100 / self.mod.COMPACT_AT) if getattr(self.mod, "COMPACT_AT", 0) else 0
        st = s.status or ("运行中" if s.busy else "空闲")
        lines.append("  状态：%s%s" % (st, C["acc"] + " " + self.spin() + C["reset"] if s.busy else ""))
        lines.append("  会话：%s · 轮次 %s · 最后活动 %s" % (s.name, s.ent.get("turns", 0),
                                                          self.hour(s.ent.get("t_end"))))
        lines.append("  上下文：%d tok / 压缩线 %d（%d%%）" % (s.ptok, self.mod.COMPACT_AT, pct))
        lines.append("  模型：%s" % (s.ent.get("model") or self.mod.MODEL))
        pf = os.path.join(self.mod._slot_dir(self.cwd), "plan.md")
        if os.path.exists(pf):
            lines += ["", "  计划（%s）：" % pf]
            try:
                lines += ["   " + l for l in open(pf, encoding="utf-8", errors="replace").read().splitlines()[:40]]
            except OSError:
                pass
        if s.tail:
            lines += ["", "  最近动作："] + ["   ⚙ " + t for t in s.tail[-8:]]
        lines += ["", C["dim"] + " ↑↓/PgUp/PgDn 滚动 · Esc 返回" + C["reset"]]
        foot = lines[-2:]
        body = lines[2:-2]
        room = max(1, self.h - 2 - len(foot))
        return lines[:2] + body[self.scroll:self.scroll + room] + foot

    def scr_rules(self):
        head = " " + C["acc"] + "项目规则" + C["reset"] + C["dim"] + " · " + RULES_F + C["reset"]
        try:
            body = open(RULES_F, encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            body = ["（无项目规则文件）", RULES_F]
        room = self.h - 4
        view = body[self.scroll:self.scroll + room]
        return [head, C["dim"] + "─" * (self.w - 2) + C["reset"]] + ["  " + l for l in view] + \
               ["", C["dim"] + " ↑↓/PgUp/PgDn 滚动 · Esc 返回" + C["reset"]]

    def scr_models(self):
        lines = [" " + C["acc"] + "模型" + C["reset"] + C["dim"] + " · " + (self.cur.label() if self.cur else "")
                 + " · 当前 " + (str(self.cur.ent.get("model") or self.mod.MODEL) if self.cur else "")
                 + C["reset"], ""]
        for i, m in enumerate(self.models):
            sel = i == self.model_i
            lines.append((C["acc"] if sel else C["fg"]) + ("  ▸ " if sel else "    ")
                         + "%-12s %-28s %s" % (m.get("name", "?"), m.get("base", "?"),
                                               m.get("model", "")) + C["reset"])
        sel = self.model_i == len(self.models)
        lines.append((C["acc"] if sel else C["dim"]) + ("  ▸ " if sel else "    ")
                     + "＋ 添加新模型" + C["reset"])
        lines += ["", C["dim"] + " ↑↓ 选择 · Enter 确定/进入 · Esc 返回" + C["reset"]]
        if self.msgline():
            lines.insert(-2, " " + self.msgline())
        return lines

    def scr_modeladd(self):
        lines = [" " + C["acc"] + "添加模型" + C["reset"] + C["dim"]
                 + " · Enter 编辑字段 · s 保存 · Esc 取消" + C["reset"], ""]
        tips = {"name": "显示名（如 qwen4）", "base": "http://127.0.0.1:18087",
                "model": "端点模型 id", "key": "Bearer key（可空）",
                "ctx": "上下文长度（可空）", "compact_at": "压缩线（可空，默认 ctx*0.95）"}
        for i, f in enumerate(self.FIELDS):
            sel = i == self.field_i
            val = self.form.get(f, "")
            shown = val if (not sel or not self.editing) else val + "▏"
            lines.append((C["acc"] if sel else C["fg"]) + ("  ▸ " if sel else "    ")
                         + "%-11s %s" % (f, shown) + C["reset"]
                         + C["dim"] + "   " + tips[f] + C["reset"])
        lines += ["", C["dim"] + " 标准格式：name / base / model 必填；base 不带 /v1/chat/completions"
                  + C["reset"]]
        if self.msgline():
            lines.insert(-2, " " + self.msgline())
        return lines

    def scr_skills(self):
        if not self.skills:
            self.load_skills()
        lines = [" " + C["acc"] + "技能" + C["reset"] + C["dim"] + " · " + self.mod.SKILL_DIR
                 + " · n 新建" + C["reset"], ""]
        for i, sk in enumerate(self.skills[:max(1, self.h - 6)]):
            sel = i == self.skill_i
            lines.append((C["acc"] if sel else C["fg"]) + ("  ▸ " if sel else "    ")
                         + sk["stem"] + C["dim"] + "  " + sk["desc"] + C["reset"])
        lines += ["", C["dim"] + " ↑↓ 选择 · Enter 看正文 · n 新建 · Esc 返回" + C["reset"]]
        if self.msgline():
            lines.insert(-2, " " + self.msgline())
        return lines

    def scr_skillview(self):
        lines = [" " + C["acc"] + "技能正文" + C["reset"] + C["dim"] + " · Esc 返回" + C["reset"]]
        room = self.h - 2
        lines += ["  " + l for l in self.skill_lines[self.scroll:self.scroll + room]]
        return lines


def run(cwd, mod, args):
    """入口：bonsai_agent.main 在 tty 无任务参数时调。"""
    Tui(cwd, mod, args).run()
