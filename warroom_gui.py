#!/usr/bin/env python3
# warroom_gui.py —— 战场指挥台·桌面版（Tkinter，复用 warroom.py 逻辑层）
# 布局：顶栏状态灯 | 左栏三区场列表 | 右上 Notebook(发射台/主脑/靶场) | 底部日志 tail
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
import threading, time, glob
from warroom import battles, fire, probe, LABS, BRAIN_URL, RUN, AI, parse_sess, sh

# 主脑注册表：url=对话端点 script=裸 llama-server 启动脚本（显存互斥，同时只能活一个）
BRAINS = {
    "BigBang":    {"url": "http://127.0.0.1:18085/v1/chat/completions", "port": 18085,
                   "script": "llamasrv_bigbang_q4km.sh"},
    "Bonsai 27B": {"url": "http://127.0.0.1:18087/v1/chat/completions", "port": 18087,
                   "script": "llamasrv_bonsai_ptq10.sh"},
}
import json, urllib.request, os, re as _re

BG, PAN, FG, DIM, ACC = "#14161a", "#1c1f26", "#cdd3dd", "#7a828e", "#4f9cf9"
FONT = ("Cascadia Code", 10)
FONT_S = ("Cascadia Code", 9)


def _parse_cmds(reply):
    """动作块入口收口：从所有 ```warroom 块内提取 JSON 动作（一块一行或多行 JSON 均可，raw_decode 扫描不惧嵌套括号/尾注）"""
    objs = []
    for fence in _re.findall(r"```warroom\s*(.*?)\s*```", reply, _re.S):
        s = fence.strip()
        dec, i = json.JSONDecoder(), 0
        while i < len(s):
            if s[i] != "{":
                i += 1
                continue
            try:
                obj, j = dec.raw_decode(s, i)
                objs.append(obj)
                i = j
            except json.JSONDecodeError:
                i += 1
    return objs

class App:
    def __init__(self, root):
        self.root = root
        root.title("WARROOM · 战场指挥台")
        root.geometry("1280x800")
        root.configure(bg=BG)
        self.style = ttk.Style()
        self.style.theme_use("clam")
        for name in ("Treeview", "Notebook", "TFrame", "TLabel", "TEntry", "TButton", "TLabelframe"):
            try:
                self.style.configure(name, background=PAN, foreground=FG, fieldbackground=PAN, bordercolor="#2a2f39", lightcolor=PAN, darkcolor=PAN)
            except tk.TclError:
                pass
        self.style.map("Treeview", background=[("selected", "#2b4a75")])
        self.sel_log = ""
        self._log_last = ""       # _poll_log 内容变化检测（不变不重刷）
        self._swarm_data = []     # 蜂窝行数据（_stop_sel 整窝停场取 dir/pids）
        self.hist = []
        self._auto_on = False      # autopilot 自主指挥循环开关
        self._auto_fail = 0        # 主脑连续失联计数（≥5 自动关，防无人值守空炮）
        self._auto_last = "无"     # 上轮动作执行结果（回灌下轮决策）
        self._streaming = False    # 主脑流式中（autopilot 巡检让位）
        self._abort = False        # 停止思考（流式中断标志）
        self._noconfirm = False    # 免确认开关（人工对话也跳过弹窗）
        self._url_now = ""         # 主线程预取的靶 URL（动作块在 work 线程执行，不能直接摸 Entry）
        self._url_dirty = False  # 用户手改过 URL 后不再自动跟随
        # 当前主脑（从启动 env 的 BRAIN_URL 反查名字；查不到算自定义）
        self.brain_now = next((n for n, v in BRAINS.items() if v["url"] == BRAIN_URL), "自定义")
        self.brain_url = BRAIN_URL
        self.brain_port = next((v["port"] for v in BRAINS.values() if v["url"] == BRAIN_URL), 0)
        self._build()
        self._poll_battles()
        self._poll_log()
        self._poll_brain_lamp()
        self._poll_lab()

    # ---------- UI 构建 ----------
    def _build(self):
        top = tk.Frame(self.root, bg=PAN, pady=6, padx=10)
        top.pack(fill="x")
        tk.Label(top, text="WARROOM", bg=PAN, fg=ACC, font=("Cascadia Code", 14, "bold")).pack(side="left")
        tk.Label(top, text="战场指挥台", bg=PAN, fg=DIM, font=FONT_S).pack(side="left", padx=8)
        self.lamp = tk.Canvas(top, width=14, height=14, bg=PAN, highlightthickness=0)
        self.lamp_id = self.lamp.create_oval(2, 2, 12, 12, fill="#d33", outline="")
        self.lamp.pack(side="right")
        self.lamp_txt = tk.Label(top, text="BigBang 探测中…", bg=PAN, fg=DIM, font=FONT_S)
        self.lamp_txt.pack(side="right", padx=6)
        self.status = tk.Label(top, text="", bg=PAN, fg="#3ecf6f", font=FONT_S)
        self.status.pack(side="right", padx=12)

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=6, pady=4)

        # 左栏：三区场列表
        left = tk.Frame(body, bg=PAN, width=360)
        left.pack(side="left", fill="y", padx=(0, 4))
        left.pack_propagate(False)
        self._tree_section(left, "靶场总览（当前+历史）", "tvT")
        self._tree_section(left, "活跃单点场", "tvA")
        self._tree_section(left, "蜂窝场", "tvS")
        self._tree_section(left, "断点场（可续跑）", "tvP")
        tk.Button(left, text="停场（SIGINT 保存断点）", command=self._stop_sel, font=FONT_S,
                  bg="#5c2b2b", fg="#fdd", activebackground="#7a3535", relief="flat", pady=4).pack(fill="x", padx=6, pady=(4, 6))

        # 右上：Notebook
        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True)
        nb = ttk.Notebook(right)
        nb.pack(fill="both", expand=True)

        # tab1 发射台
        f1 = tk.Frame(nb, bg=PAN, padx=12, pady=8)
        nb.add(f1, text=" 发射台 ")
        tk.Label(f1, text="靶 URL（下拉选历史靶，或手填）", bg=PAN, fg=DIM, font=FONT_S).grid(row=0, column=0, sticky="w", pady=4)
        self.e_url = ttk.Combobox(f1, font=FONT_S, width=54)
        self.e_url.set("http://127.0.0.1:18090")
        self.e_url.grid(row=0, column=1, sticky="ew", pady=4, padx=6)
        self.e_url.bind("<Button-1>", lambda e: self._refresh_url_dropdown())
        self.e_url.bind("<KeyRelease>", self._url_user_edit)
        row1 = tk.Frame(f1, bg=PAN); row1.grid(row=1, column=0, columnspan=2, sticky="ew", pady=4)
        tk.Label(row1, text="引擎", bg=PAN, fg=DIM, font=FONT_S).pack(side="left")
        self.e_engine = ttk.Combobox(row1, values=["bigbang", "bonsai", "api"], width=10, font=FONT_S)
        self.e_engine.set("bigbang"); self.e_engine.pack(side="left", padx=6)
        tk.Label(row1, text="slot", bg=PAN, fg=DIM, font=FONT_S).pack(side="left", padx=(12, 0))
        self.e_slot = tk.Entry(row1, width=8, font=FONT, bg=BG, fg=FG, insertbackground=FG, relief="flat")
        self.e_slot.pack(side="left", padx=6)
        tk.Label(row1, text="蜂窝兵种", bg=PAN, fg=DIM, font=FONT_S).pack(side="left", padx=(12, 0))
        self.e_agents = tk.Entry(row1, width=18, font=FONT, bg=BG, fg=FG, insertbackground=FG, relief="flat")
        self.e_agents.insert(0, "recon,exploit"); self.e_agents.pack(side="left", padx=6)
        btns = tk.Frame(f1, bg=PAN); btns.grid(row=2, column=0, columnspan=2, sticky="w", pady=10)
        for txt, cmd in (("发动单点", self._fire_single), ("发动蜂窝", self._fire_swarm),
                         ("单点断点重续", self._resume_single), ("蜂窝断点重续", self._resume_swarm)):
            tk.Button(btns, text=txt, command=cmd, font=FONT_S, bg="#2b4a75", fg="#dfe9f7",
                      activebackground="#33598c", relief="flat", padx=12, pady=4).pack(side="left", padx=(0, 8))
        f1.columnconfigure(1, weight=1)
        tk.Label(f1, text="提示：断点重续用左栏「断点场」对应靶 URL；停场在左栏选中后点底部红钮", bg=PAN, fg=DIM, font=FONT_S).grid(row=3, column=0, columnspan=2, sticky="w")

        # tab2 主脑对话
        f2 = tk.Frame(nb, bg=PAN, padx=10, pady=8)
        nb.add(f2, text=" 主脑对话 ")
        self.chat = scrolledtext.ScrolledText(f2, font=FONT_S, bg=BG, fg=FG, wrap="word", relief="flat", state="disabled")
        self.chat.pack(fill="both", expand=True)
        self.chat.tag_config("you", foreground=ACC)
        self.chat.tag_config("brain", foreground="#3ecf6f")
        self.chat.tag_config("think", foreground="#6b7280", font=(FONT_S[0], 8))  # 思考灰小字
        bar = tk.Frame(f2, bg=PAN); bar.pack(fill="x", pady=6)
        self.brain_var = tk.StringVar(value=self.brain_now)
        bb = ttk.Combobox(bar, textvariable=self.brain_var, values=list(BRAINS) + ["自定义"],
                          width=10, state="readonly")
        bb.pack(side="left", padx=(0, 8))
        bb.bind("<<ComboboxSelected>>", self._switch_brain)
        self.e_chat = tk.Entry(bar, font=FONT, bg=BG, fg=FG, insertbackground=FG, relief="flat")
        self.e_chat.pack(side="left", fill="x", expand=True, ipady=4)
        self.e_chat.bind("<Return>", lambda e: self._chat_send())
        tk.Button(bar, text="发送", command=self._chat_send, font=FONT_S, bg="#2b4a75", fg="#dfe9f7",
                  activebackground="#33598c", relief="flat", padx=14).pack(side="left", padx=(8, 0))
        self.btn_conf = tk.Button(bar, text="免确认 关", command=self._confirm_toggle, font=FONT_S,
                                  bg="#3a3f47", fg=FG, activebackground="#4a5058", relief="flat", padx=8)
        self.btn_conf.pack(side="right", padx=(4, 0))
        self.btn_stop = tk.Button(bar, text="■", command=self._brain_abort, font=FONT_S,
                                  bg="#3a3f47", fg="#e86", activebackground="#4a5058", relief="flat", padx=8)
        self.btn_stop.pack(side="right", padx=(4, 0))
        self.btn_auto = tk.Button(bar, text="autopilot 关", command=self._autopilot_toggle, font=FONT_S,
                                  bg="#3a3f47", fg=FG, activebackground="#4a5058", relief="flat", padx=10)
        self.btn_auto.pack(side="right", padx=(8, 0))
        self.e_auto_gap = tk.Entry(bar, width=4, font=FONT_S, bg=BG, fg=FG, insertbackground=FG, relief="flat")
        self.e_auto_gap.insert(0, "180"); self.e_auto_gap.pack(side="right")
        tk.Label(bar, text="秒", bg=PAN, fg=DIM, font=FONT_S).pack(side="right")
        self._chat_append("brain", f"{self.brain_now} 主脑就绪后可直接对话指挥（左侧下拉可切换主脑）。\n")

        # tab3 靶场
        f3 = tk.Frame(nb, bg=PAN, padx=12, pady=10)
        nb.add(f3, text=" 靶场 ")
        self.lab_btns = {}
        for i, (key, lab) in enumerate(LABS.items()):
            row = tk.Frame(f3, bg=PAN); row.pack(fill="x", pady=8)
            tk.Label(row, text=lab["name"], bg=PAN, fg=FG, font=FONT).pack(side="left")
            st = tk.Label(row, text="探测中…", bg=PAN, fg=DIM, font=FONT_S); st.pack(side="left", padx=12)
            btn = tk.Button(row, text="拉起", font=FONT_S, bg="#2b4a75", fg="#dfe9f7",
                            activebackground="#33598c", relief="flat", padx=12,
                            command=lambda k=key: self._lab_up(k))
            btn.pack(side="right")
            self.lab_btns[key] = (st, btn)

        # 底部：日志 tail
        logf = tk.LabelFrame(self.root, text=" 实时日志（选中左栏任意场） ", bg=PAN, fg=DIM, font=FONT_S, bd=1)
        logf.pack(fill="both", side="bottom", padx=6, pady=(4, 6), expand=False)
        self.logview = scrolledtext.ScrolledText(logf, font=("Cascadia Code", 9), bg=BG, fg="#a8b3c2",
                                                 wrap="none", relief="flat", height=12, state="disabled")
        self.logview.pack(fill="both", expand=True, padx=4, pady=4)

    def _tree_section(self, parent, title, attr):
        tk.Label(parent, text=title, bg=PAN, fg=DIM, font=FONT_S, anchor="w").pack(fill="x", padx=8, pady=(6, 1))
        tv = ttk.Treeview(parent, show="headings", selectmode="browse", style=f"{attr}.Treeview")
        cols = ("info", "extra")
        tv["columns"] = cols
        tv.heading("info", text=title)
        tv.heading("extra", text="")
        tv.column("info", width=250)
        tv.column("extra", width=90, anchor="w")
        tv.pack(fill="both", expand=True, padx=6, pady=2)
        tv.bind("<<TreeviewSelect>>", self._on_select)
        setattr(self, attr, tv)

    # ---------- 轮询 ----------
    def _url_user_edit(self, _e=None):
        self._url_dirty = True

    def _refresh_url_dropdown(self):
        """下拉候选：本地靶场 + 活跃场/断点场聚合的真实靶 URL（去重，新的在前）"""
        urls = [v["url"] for v in LABS.values()]
        try:
            d = battles()
            urls += [b["url"] for b in d["active"] if b.get("url")]
            urls += [s["url"] for s in d["sessions"] if s.get("url")]
        except Exception:
            pass
        seen, out = set(), []
        for u in urls:
            if u and u not in seen:
                seen.add(u); out.append(u)
        self.e_url["values"] = out[:25]

    def _poll_battles(self):
        try:
            d = battles()
            self._fill(self.tvA, [(f"● {b['engine']}{'·'+b['slot'] if b['slot'] else ''}  pid={b['pid']}", b["url"][:52]) for b in d["active"]], d["active"], "log")
            self._fill(self.tvS, [(f"◆ {s['dir']}", ("LIVE 兵x%d" % s["n_soldiers"]) if s["live"] else "结束") for s in d["swarms"]], d["swarms"], "log")
            self._swarm_data = d["swarms"]
            rows = []
            for s in d["sessions"]:
                u = (s.get("url") or "?").replace("https://", "").replace("http://", "")
                rows.append((f"● {s['file'].replace('sess_','').replace('.json','')}",
                             f"{u[:34]} | r{s['round']} 旗{s['nflags']} {s['mtime']//60}分前"))  # 1004：URL 随行显示，选中即回填 e_url，停场后可直接重续
            self._fill(self.tvP, rows, d["sessions"], "file")
            self._sess_data = d["sessions"]
            # 靶场总览：活跃场+断点场按 URL 聚合（当前在打/历史打过）
            targets = {}
            for b in d["active"]:
                if b.get("url"):
                    t = targets.setdefault(b["url"], {"url": b["url"], "live": 0, "n": 0, "round": None, "flags": 0, "mtime": 0})
                    t["live"] += 1
            for s in d["sessions"]:
                u = s.get("url")
                if not u:
                    continue
                t = targets.setdefault(u, {"url": u, "live": 0, "n": 0, "round": None, "flags": 0, "mtime": None})
                t["n"] += 1
                if s.get("round") is not None:
                    t["round"] = max(t["round"] or 0, s["round"])
                t["flags"] += s["nflags"] or 0
                if t["mtime"] is None or s["mtime"] < t["mtime"]:  # 取最新一条断点的时间
                    t["mtime"] = s["mtime"]
            tlist = sorted(targets.values(), key=lambda t: (-t["live"], t["mtime"] if t["mtime"] is not None else 10**9))
            self._fill(self.tvT, [((("▶ " if t["live"] else "· ") + t["url"])[:58],
                                   (f"在打x{t['live']} " if t["live"] else "") + (f"场{t['n']} r{t['round']} 旗{t['flags']}" if t["n"] else ""))
                                  for t in tlist], tlist, "url")
            # URL 框自动跟随最新靶（用户手改后不覆盖）
            if tlist and not self._url_dirty:
                self.e_url.set(tlist[0]["url"])
            # 启动即有日志：无人点击时自动选中第一个活跃场
            if not self.sel_log and d["active"]:
                b = d["active"][0]
                log = b.get("log") or self._latest_log_of(b["url"])
                if log:
                    self.sel_log = log
                    self._set_status(f"日志源(自动): {os.path.basename(log)}")
        except Exception as e:
            self._set_status(f"battles 轮询异常: {e}", err=True)
        self.root.after(2000, self._poll_battles)

    def _fill(self, tv, rows, data, logkey):
        sel_vals = tv.item(tv.selection()[0], "values") if tv.selection() else None
        tv.delete(*tv.get_children())
        for row, meta in zip(rows, data):
            log = meta.get(logkey) or ""
            if logkey == "file":
                log = f"{RUN}/{meta['file']}"
            iid = tv.insert("", "end", values=row)
            tv.item(iid, tags=(log,))
            if sel_vals and tuple(row) == tuple(sel_vals):  # iid 刷新后必变，按内容恢复选中态
                tv.selection_set(iid)

    def _latest_log_of(self, url):
        """某靶 URL 的最新日志：单点日志优先，无则搜该靶蜂窝目录里的兵日志"""
        if not url:
            return ""
        host = url.split("//")[-1].split("/")[0].replace(":", "_")
        keys = {host, host.replace(".", "_")}  # 单点日志带点 / 蜂窝目录下划线两种形态
        best, bt = "", 0
        for p in set(glob.glob(f"{RUN}/*.log") + glob.glob(f"{RUN}/swarm_*/*.log")
                     + glob.glob(f"{RUN}/swarm_*/**/*.log", recursive=True)):
            base = os.path.basename(p)
            if base.startswith(("ui_", "warroom")):
                continue
            if not any(k and k in p for k in keys):
                continue
            t = os.path.getmtime(p)
            if t > bt:
                best, bt = p, t
        return best

    def _on_select(self, _e=None):
        # 遍历各 tree，取有 selection 的那个
        for t in (self.tvT, self.tvA, self.tvS, self.tvP):
            sel = t.selection()
            if not sel:
                continue
            tags = t.item(sel[0], "tags")
            path = tags[0] if tags else ""
            if path and path.startswith("/home"):
                self.sel_log = path
                self._set_status(f"日志源: {os.path.basename(path)}")
            if t is self.tvT:  # 靶场总览：回填 URL + 联动该靶活跃日志
                idx = t.index(sel[0])
                if path and path.startswith("http"):
                    self._url_dirty = True
                    self.e_url.set(path)
                log = self._latest_log_of(path)
                if log:
                    self.sel_log = log
                    self._set_status(f"日志源: {os.path.basename(log)}")
                else:
                    self._set_status("该靶无活跃日志（未在打或无日志文件）", err=True)
            elif t is self.tvP:  # 断点场选中 → 自动回填真实靶 URL（messages[0] 提取）
                idx = t.index(sel[0])
                if 0 <= idx < len(self._sess_data):
                    u = self._sess_data[idx].get("url")
                    if u:
                        self.e_url.set(u)
            return

    def _poll_log(self):
        if self.sel_log and os.path.isfile(self.sel_log):
            try:
                with open(self.sel_log, errors="replace") as f:
                    content = "".join(f.readlines()[-200:])
                if content != self._log_last:  # 内容没变不重刷；用户翻看历史时不再被拽回底部
                    self._log_last = content
                    at_end = self.logview.yview()[1] > 0.98
                    self.logview.config(state="normal")
                    self.logview.delete("1.0", "end")
                    self.logview.insert("1.0", content)
                    self.logview.config(state="disabled")
                    if at_end:
                        self.logview.see("end")
            except OSError:
                pass
        self.root.after(3000, self._poll_log)

    def _poll_brain_lamp(self):
        def work():
            up = probe(f"http://127.0.0.1:{self.brain_port}/v1/models", timeout=3)
            self.root.after(0, lambda: (
                self.lamp.itemconfig(self.lamp_id, fill="#3ecf6f" if up else "#d33"),
                self.lamp_txt.config(text=f"{self.brain_now} 在线" if up else f"{self.brain_now} :{self.brain_port} 离线", fg="#3ecf6f" if up else DIM)))
        threading.Thread(target=work, daemon=True).start()
        self.root.after(30000, self._poll_brain_lamp)

    def _poll_lab(self):
        def work():
            states = {k: probe(v["url"], 2) for k, v in LABS.items()}
            def apply():
                for k, up in states.items():
                    st, btn = self.lab_btns[k]
                    st.config(text="在线" if up else "离线", fg="#3ecf6f" if up else DIM)
                    btn.config(state="normal" if not up else "disabled", text="已在线" if up else "拉起")
            self.root.after(0, apply)
        threading.Thread(target=work, daemon=True).start()
        self.root.after(15000, self._poll_lab)

    # ---------- 动作 ----------
    def _set_status(self, msg, err=False):
        self.status.config(text=msg, fg="#e86" if err else "#3ecf6f")
        self.root.after(6000, lambda: self.status.config(text=""))

    def _fire_single(self):
        url = self.e_url.get().strip()
        if not url.startswith("http"):
            return self._set_status("url 必须以 http 开头", err=True)
        engine, slot = self.e_engine.get(), self.e_slot.get().strip()
        extra = f"slot={slot}" if slot else ""
        fire(f"echo '' | nohup env ENGINE={engine} ./run.sh {url} {extra}".strip() + f" > run/ui_fire_{time.strftime('%m%d_%H%M%S')}.log 2>&1 &", "FIRE")
        self._set_status(f"[OK] {engine} 单点已发射")

    def _fire_swarm(self):
        url = self.e_url.get().strip()
        if not url.startswith("http"):
            return self._set_status("url 必须以 http 开头", err=True)
        agents = self.e_agents.get().strip()
        extra = f"agents={agents}" if agents else ""
        fire(f"echo '' | nohup ./swarm.sh {url} {extra}".strip() + f" > run/ui_swarm_{time.strftime('%m%d_%H%M%S')}.log 2>&1 &", "SWARM")
        self._set_status("[OK] 蜂窝已发射")

    def _resume(self, script, tag):
        url = self.e_url.get().strip()
        if not url.startswith("http"):
            return self._set_status("url 必须以 http 开头", err=True)
        fire(f"echo '' | nohup {script} {url} resume > run/ui_resume_{time.strftime('%m%d_%H%M%S')}.log 2>&1 &", tag)
        self._set_status(f"[OK] 断点重续已发射({tag})")

    def _resume_single(self): self._resume("./run.sh", "RESUME")
    def _resume_swarm(self): self._resume("./swarm.sh", "RESUME-SWARM")

    def _stop_sel(self):
        import re as _re, subprocess
        # 蜂窝场选中：整窝 SIGINT 停场（master+全兵，断点各自保存）
        sel = self.tvS.selection()
        if sel:
            idx = self.tvS.index(sel[0])
            s = self._swarm_data[idx] if 0 <= idx < len(self._swarm_data) else None
            if not s or not s.get("live"):
                return self._set_status("该蜂窝不在活跃状态", err=True)
            pids = ([s["master_pid"]] if s.get("master_pid") else []) + list(s.get("pids") or [])
            if not pids:
                return self._set_status(f"{s['dir']} 无可停进程", err=True)
            if not messagebox.askyesno("整窝停场", f"{s['dir']} 共{len(pids)}进程 SIGINT 停场并保存断点?"):
                return
            for p in pids:
                subprocess.run(["kill", "-INT", str(p)], capture_output=True)
            with open(f"{RUN}/warroom.log", "a") as f:
                f.write(f"{time.strftime('%m%d %H:%M:%S')} [STOP-SWARM] INT -> {pids}\n")
            return self._set_status(f"[OK] 整窝停场 {s['dir']}（{len(pids)}进程，断点已存）")
        sel = self.tvA.selection()
        if not sel:
            return self._set_status("先在左栏「活跃单点场/蜂窝场」选中一行", err=True)
        # pid 在行文本里（tvA 第一列含 pid=）
        head = self.tvA.item(sel[0], "values")[0]
        m = _re.search(r"pid=(\d+)", head)
        if not m:
            return self._set_status("未解析出 pid", err=True)
        pid = m.group(1)
        if not messagebox.askyesno("停场", f"对 pid={pid} 发 SIGINT 停场并保存断点?"):
            return
        subprocess.run(["kill", "-INT", pid], capture_output=True)
        with open(f"{RUN}/warroom.log", "a") as f:
            f.write(f"{time.strftime('%m%d %H:%M:%S')} [STOP] INT -> {pid}\n")
        self._set_status(f"[OK] SIGINT -> {pid}（收割后写断点退出）")

    def _lab_up(self, name):
        if probe(LABS[name]["url"], 2):
            return self._set_status(f"{name} 已在线")
        fire(LABS[name]["cmd"], f"LAB-{name}")
        self._set_status(f"[OK] {name} 拉起命令已发（等 10s 探活）")

    # ---------- 主脑指挥模式 ----------
    def _switch_brain(self, ev=None):
        """下拉切换主脑；目标 server 不在时自动换防（杀旧→拉新→等健康），显存互斥下串行"""
        name = self.brain_var.get()
        if name == self.brain_now or name == "自定义":
            return
        info = BRAINS[name]
        def work():
            self._chat_append("brain", f"[系统] 切换主脑 → {name} …\n")
            if probe(f"http://127.0.0.1:{info['port']}/v1/models", 3):
                pass  # 目标已在跑，直接切
            else:
                # 换防确认（杀当前主脑 server）
                old = BRAINS.get(self.brain_now, {}).get("port", 0)
                if old and old != info["port"]:
                    ok = []
                    self.root.after(0, lambda: ok.append(
                        messagebox.askyesno("主脑换防",
                            f"{name} 未运行。\n显存互斥需先停 {self.brain_now}(:{old}) 再拉起 {name}(:{info['port']})，继续？")))
                    while not ok and self.root.winfo_exists():
                        time.sleep(0.05)
                    if not ok or not ok[0]:
                        self.root.after(0, lambda: self.brain_var.set(self.brain_now))
                        self._chat_append("brain", "[系统] 已取消，主脑不变。\n")
                        return
                    pids = [l.split()[0] for l in sh(f"pgrep -f 'llama-server.*--port {old}'").splitlines()]
                    for p in pids:
                        sh(f"kill {p}")
                    for _ in range(20):  # 等旧 server 退干净释放显存
                        if not sh(f"pgrep -f 'llama-server.*--port {old}'").strip():
                            break
                        time.sleep(1)
                fire(f"nohup bash {info['script']} > /dev/null 2>&1 &", f"BRAIN-SWITCH-{name}")
                self._chat_append("brain", f"[系统] {name} 加载中（约 30-60s）…\n")
                for i in range(120):  # 轮询健康，最长 2 分钟
                    if probe(f"http://127.0.0.1:{info['port']}/v1/models", 2):
                        break
                    time.sleep(1)
                else:
                    self._chat_append("brain", f"[系统] {name} 2 分钟未就绪，切换失败，请查 {info['script']}。\n")
                    return
            self.brain_now, self.brain_url, self.brain_port = name, info["url"], info["port"]
            self._chat_append("brain", f"[系统] 主脑已切换为 {name}（:{info['port']}）。\n")
        threading.Thread(target=work, daemon=True).start()

    def _swarm_digest(self, d):
        """蜂窝场内部实况：黑板尾部消息 + intel 战果 + 断点轮次（问进度的数据源）"""
        sd = f"{RUN}/{d}"
        digest = {"目录": d, "兵数": 0}
        try:
            with open(f"{sd}/intel.json") as f:
                intel = json.load(f)
            eps, creds, facts = intel.get("eps", []), intel.get("creds", []), intel.get("facts", [])
            p1 = sum(1 for x in facts if "P1" in x)
            digest["战果"] = f"端点{len(eps)} 凭证{len(creds)} 情报{len(facts)}" + (f" 含{p1}条P1级发现" if p1 else "")
            if facts:
                digest["情报库尾部"] = [x[:150] for x in facts[-8:]]  # 精炼VERIFIED情报原文，判断突破性看这里
            if eps:
                digest["端点样例"] = str(eps[:2])[:120]
            if creds:
                digest["凭证样例"] = str(creds[:2])[:120]
        except (OSError, json.JSONDecodeError):
            pass
        msgs = []
        try:
            with open(f"{sd}/blackboard.jsonl", "rb") as f:
                f.seek(0, 2)
                size = f.tell()
                f.seek(max(0, size - 8000))
                for line in f.read().decode(errors="replace").splitlines()[1:]:
                    try:
                        j = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    text = str(j.get("text", ""))
                    if "killed by signal" in text:  # KIA 广播无信息量，跳过
                        continue
                    msgs.append(f"[{j.get('from','?')}] {text[:80]}")
            digest["黑板尾部"] = msgs[-6:]
        except OSError:
            pass
        # 断点轮次（按该靶的 sess）
        try:
            host = d.removeprefix("swarm_")
            rounds = []
            for p in glob.glob(f"{RUN}/sess_*.json"):
                info = parse_sess(p)
                if info.get("url") and host.replace("_", ".") in info["url"].replace(":", "."):
                    r = info.get("round")
                    if r is not None:
                        eng = os.path.basename(p).removeprefix("sess_").split("_")[0]
                        rounds.append(f"{eng}r{r}旗{info.get('nflags',0)}")
            if rounds:
                digest["轮次"] = rounds[:8]
        except Exception:
            pass
        # 1004 兵动作流：每兵 launch.log 尾部最近动作行（轮次/http/战果类）——主脑"当前焦点在干什么"的数据源
        try:
            flow = []
            for lg in sorted(glob.glob(f"{sd}/*.launch.log"), key=os.path.getmtime, reverse=True)[:6]:
                name = os.path.basename(lg).replace(".launch.log", "")
                with open(lg, errors="replace") as f:
                    lines = f.readlines()
                hits = [ln.rstrip() for ln in lines[-60:]
                        if ln.startswith("[r") or "[http]" in ln or "[flag]" in ln or "[submit" in ln or "[loot" in ln]
                for h in hits[-2:]:
                    flow.append(f"{name}: {h.strip()[:110]}")
            if flow:
                digest["兵动作流"] = flow[-10:]
        except Exception:
            pass
        return digest

    def _brain_system(self):
        """战场实况 + 动作协议注入 system（含蜂窝内部：黑板/intel/轮次，主脑能答进度）"""
        try:
            d = battles()
        except Exception:
            d = {"active": [], "sessions": [], "swarms": []}
        brief = {
            "活跃单点场": [{"engine": b["engine"], "slot": b["slot"], "pid": b["pid"]} for b in d["active"]],
            "蜂窝实况": [dict(self._swarm_digest(s["dir"]), 兵数=s["n_soldiers"],
                        master_pid=s.get("master_pid"), 兵pid=s.get("pids"))
                        for s in d["swarms"] if s["live"]],
            "断点top5": [{"file": s["file"], "round": s["round"], "flags": s["nflags"], "url": s["url"]} for s in d["sessions"][:5]],
            "靶场": {k: probe(v["url"], 1.5) for k, v in LABS.items()},
        }
        return (
            "你是 warroom 战场指挥台的主脑，负责辅助指挥 Web 攻击训练场。\n"
            "## 当前战场实况（自动刷新）\n" + json.dumps(brief, ensure_ascii=False, indent=None) + "\n"
            "## 动作协议\n"
            "用户要求发起/停止操作时，在回复末尾输出一个 ```warroom 代码块，内含一行或多行 JSON（每行一个动作，按序执行）：\n"
            '{"action":"fire","url":"http://..","engine":"bigbang","slot":""}  # 发动单点\n'
            '{"action":"swarm","url":"http://.."}                             # 发动蜂窝\n'
            '{"action":"resume","url":"http://.."}                            # 单点断点重续\n'
            '{"action":"resume_swarm","url":"http://.."}                      # 蜂窝断点重续\n'
            '{"action":"stop","pid":12345}                                    # 停场保存断点\n'
            '{"action":"stop_swarm","dir":"swarm_all17_example_com"}             # 整窝停场保存断点(master+全兵,dir见蜂窝实况)\n'
            '{"action":"order","text":"全员令：优先打上传接口"}                 # 广播令→黑板 urgent，全员下轮首要执行\n'
            '{"action":"steer","to":"exploit","text":"弃当前链改打后台"}        # 定向令→该兵信箱，下轮最优先执行\n'
            '{"action":"sh","cmd":"ffuf -w /path/dict.txt -u http://t/FUZZ -t 20","bg":1}  # 任意 shell（cwd=ai/，60s 超时；战场文件全在 run/ 下；长扫描加 bg:1 后台跑返回日志路径，稍后 read 查）\n'
            '{"action":"read","path":"swarm_x/recon.launch.log","lines":50}    # 读文件尾部原文（相对=run/ 下；黑板/intel/兵日志/战报均可）\n'
            '{"action":"lab","name":"pygoat"}                                 # 拉起本地靶场\n'
            "规则：问进度→只依据实况作答，不编造；下令→给出简短理由再加动作块；"
            "一回复可输出多个动作块，按序执行；"
            "摘要不够用时先用 read/sh 自取原文/实时日志再决策（别凭摘要编）；"
            "下作战指令用 order/steer（依据兵动作流判断谁在干什么、哪需要转向）；"
            "url 缺省时取实况里最近的靶；不确定就先问。回复用中文，简洁。"
        )

    def _exec_warroom_cmd(self, cmd, auto=False):
        """解析并执行主脑返回的 warroom 动作块（work 线程跑；弹窗经 _ask 转主线程，sh 60s 阻塞不冻 UI）"""
        auto = auto or self._noconfirm
        act = cmd.get("action")
        url = (cmd.get("url") or self._url_now).strip()
        if act == "fire":
            engine = cmd.get("engine", "bigbang")
            slot = cmd.get("slot", "")
            extra = f"slot={slot}" if slot else ""
            if not auto and not self._ask("主脑指令", f"发动单点攻击?\n{engine} → {url}"):
                return "已取消"
            fire(f"echo '' | nohup env ENGINE={engine} ./run.sh {url} {extra}".strip() + f" > run/ui_fire_{time.strftime('%m%d_%H%M%S')}.log 2>&1 &", "BRAIN-FIRE")
            return f"已发射: {engine} 单点 → {url}"
        if act == "swarm":
            if not auto and not self._ask("主脑指令", f"发动蜂窝攻击?\n→ {url}"):
                return "已取消"
            fire(f"echo '' | nohup ./swarm.sh {url} > run/ui_swarm_{time.strftime('%m%d_%H%M%S')}.log 2>&1 &", "BRAIN-SWARM")
            return f"已发射: 蜂窝 → {url}"
        if act in ("resume", "resume_swarm"):
            script = "./run.sh" if act == "resume" else "./swarm.sh"
            if not auto and not self._ask("主脑指令", f"断点重续({act})?\n→ {url}"):
                return "已取消"
            fire(f"echo '' | nohup {script} {url} resume > run/ui_resume_{time.strftime('%m%d_%H%M%S')}.log 2>&1 &", f"BRAIN-{act}")
            return f"已续跑: {url}"
        if act == "stop":
            pid = str(cmd.get("pid", ""))
            if not pid.isdigit():
                return "stop 需要 pid（见实况活跃场）"
            if not auto and not self._ask("主脑指令", f"停场 pid={pid} 并保存断点?"):
                return "已取消"
            import subprocess
            subprocess.run(["kill", "-INT", pid], capture_output=True)
            with open(f"{RUN}/warroom.log", "a") as f:
                f.write(f"{time.strftime('%m%d %H:%M:%S')} [BRAIN-STOP] INT -> {pid}\n")
            return f"已停场: pid={pid}"
        if act == "stop_swarm":
            sd = (cmd.get("dir") or "").strip()
            try:
                cand = next((s for s in battles()["swarms"] if s["dir"] == sd and s["live"]), None)
            except Exception:
                cand = None
            if not cand:
                return f"无活跃蜂窝: {sd or '(缺 dir，见蜂窝实况目录)'}"
            pids = ([cand["master_pid"]] if cand.get("master_pid") else []) + list(cand.get("pids") or [])
            if not pids:
                return f"{sd} 无可停进程"
            if not auto and not self._ask("主脑指令", f"整窝停场并保存断点?\n{sd} 共{len(pids)}进程: {pids}"):
                return "已取消"
            import subprocess
            for p in pids:
                subprocess.run(["kill", "-INT", str(p)], capture_output=True)
            with open(f"{RUN}/warroom.log", "a") as f:
                f.write(f"{time.strftime('%m%d %H:%M:%S')} [BRAIN-STOP-SWARM] INT -> {pids}\n")
            return f"已停窝: {sd}（{len(pids)}进程，断点已存）"
        if act == "order":
            txt = (cmd.get("text") or "").strip()
            if not txt:
                return "order 需要 text"
            if not auto and not self._ask("主脑广播令", f"写入蜂窝黑板（urgent，全员下轮首要执行）?\n\n{txt}"):
                return "已取消"
            return self._post_swarm_bus(None, txt, "order")
        if act == "steer":
            to, txt = (cmd.get("to") or "").strip(), (cmd.get("text") or "").strip()
            if not to or not txt:
                return "steer 需要 to（兵名）+ text"
            if not auto and not self._ask("主脑定向令", f"写入 {to} 信箱（下轮最优先执行）?\n\n{txt}"):
                return "已取消"
            return self._post_swarm_bus(to, txt, "steer")
        if act == "sh":
            c = (cmd.get("cmd") or "").strip()
            if not c:
                return "sh 需要 cmd"
            if not auto and not self._ask("主脑指令", f"执行 shell 命令?\n\n{c}"):
                return "已取消"
            import subprocess
            bg = bool(cmd.get("bg"))
            with open(f"{RUN}/warroom.log", "a") as f:
                f.write(f"{time.strftime('%m%d %H:%M:%S')} [BRAIN-SH{'-BG' if bg else ''}] {c}\n")
            if bg:  # 长扫描/下载类：nohup 脱离后台跑，立返日志路径，稍后 read 查尾部
                lp = f"brain_sh_{time.strftime('%m%d_%H%M%S')}.log"
                subprocess.Popen(f"{c} > run/{lp} 2>&1", shell=True, cwd=AI, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                return f"已后台执行 → 日志 run/{lp}（稍后用 read 查：{{\"action\":\"read\",\"path\":\"{lp}\"}}）"
            try:
                r = subprocess.run(c, shell=True, capture_output=True, text=True, timeout=60, cwd=AI)
                out = r.stdout + (f"\n[stderr] {r.stderr}" if r.stderr.strip() else "")
                return f"exit={r.returncode}\n{out.strip()[-3000:] or '(无输出)'}"
            except subprocess.TimeoutExpired:
                return "sh 超时(60s)已杀——长命令加 \"bg\":1 后台跑"
        if act == "read":
            p = (cmd.get("path") or "").strip()
            if not p:
                return "read 需要 path"
            try:
                n = max(1, min(int(cmd.get("lines", 50)), 500))
            except (TypeError, ValueError):
                n = 50
            fp = p if p.startswith("/") else f"{RUN}/{p}"
            try:
                with open(fp, errors="replace") as f:
                    return "".join(f.readlines()[-n:]).strip()[-4000:] or "(空文件)"
            except OSError as e:
                return f"read 失败: {e}"
        if act == "lab" and cmd.get("name") in LABS:
            name = cmd["name"]
            if probe(LABS[name]["url"], 2):
                return f"{name} 已在线"
            fire(LABS[name]["cmd"], f"BRAIN-LAB-{name}")
            return f"已拉起: {name}"
        return f"未知动作: {act}"

    def _post_swarm_bus(self, to, txt, mtype):
        """1004 主脑下令落总线：to=None 广播黑板 urgent / to=兵名 写信箱 steer——兵下轮首要执行"""
        import fcntl
        # 找当前活跃蜂窝（默认最近活的）
        try:
            d = battles()
        except Exception:
            return "战场状态不可用"
        live = [s["dir"] for s in d["swarms"] if s["live"]]
        if not live:
            return "无活跃蜂窝（先发场再下令）"
        sd = f"{RUN}/{live[0]}"
        rec = {"from": "operator", "to": to or "all", "type": mtype, "kind": mtype,
               "priority": "urgent", "text": txt, "ts": time.time()}
        path = f"{sd}/mailbox/{to}.jsonl" if to else f"{sd}/blackboard.jsonl"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".lock", "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            try:
                with open(path, "a") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            finally:
                fcntl.flock(lk, fcntl.LOCK_UN)
        with open(f"{RUN}/warroom.log", "a") as f:
            f.write(f"{time.strftime('%m%d %H:%M:%S')} [BRAIN-{mtype.upper()}] {'->' + to if to else '->all'} {txt[:80]}\n")
        return f"已下令({'定向 ' + to if to else '全员广播'}) → {live[0]}"

    # ---------- autopilot 自主指挥 ----------
    def _autopilot_toggle(self):
        self._auto_on = not self._auto_on
        if self._auto_on:
            self._auto_fail = 0
            gap = self.e_auto_gap.get().strip()
            gap = gap if gap.isdigit() else "180"
            self.btn_auto.config(text="AUTO ON", bg="#5c2b2b", fg="#fdd")
            self._chat_append("brain", f"[系统] autopilot 开启：每 {gap}s 自主巡检，动作块免确认直接执行，聊天窗全程可见。\n")
            with open(f"{RUN}/warroom.log", "a") as f:
                f.write(f"{time.strftime('%m%d %H:%M:%S')} [AUTO-ON] gap={gap}s brain={self.brain_now}\n")
            self._autopilot_tick()
        else:
            self.btn_auto.config(text="autopilot 关", bg="#3a3f47", fg=FG)
            self._chat_append("brain", "[系统] autopilot 已关闭。\n")
            with open(f"{RUN}/warroom.log", "a") as f:
                f.write(f"{time.strftime('%m%d %H:%M:%S')} [AUTO-OFF]\n")

    def _autopilot_tick(self):
        if not self._auto_on:
            return
        if not self._streaming:  # 主脑空转才巡检，流式中顺延一轮
            q = (f"[AUTOPILOT 巡检 {time.strftime('%H:%M:%S')}] 动作将免确认直接执行。"
                 f"上轮动作结果: {self._auto_last}。"
                 "请依据实况自主决策：无新情况则一句话汇报；有需要干预的"
                 "（空转/死通道/该停/该续/该下令/该开新场）输出动作块并给理由。")
            self._brain_round(q, auto=True)
        gap = self.e_auto_gap.get().strip()
        gap = int(gap) if gap.isdigit() else 180
        self.root.after(gap * 1000, self._autopilot_tick)

    def _confirm_toggle(self):
        """免确认开关：人工对话动作也跳过弹窗（warroom.log 留审计）"""
        self._noconfirm = not self._noconfirm
        if self._noconfirm:
            self.btn_conf.config(text="免确认 开", bg="#5c2b2b", fg="#fdd")
            self._chat_append("brain", "[系统] 免确认已开：人工下令不再弹窗，直接执行。\n")
        else:
            self.btn_conf.config(text="免确认 关", bg="#3a3f47", fg=FG)
            self._chat_append("brain", "[系统] 免确认已关：人工下令恢复弹窗确认。\n")
        with open(f"{RUN}/warroom.log", "a") as f:
            f.write(f"{time.strftime('%m%d %H:%M:%S')} [NOCONFIRM-{'ON' if self._noconfirm else 'OFF'}]\n")

    def _ask(self, title, msg):
        """线程安全确认弹窗：work 线程调用，弹窗转主线程，Event 等结果"""
        ev = threading.Event(); res = [False]
        def go():
            res[0] = messagebox.askyesno(title, msg)
            ev.set()
        self.root.after(0, go)
        ev.wait()
        return res[0]

    def _brain_abort(self):
        """停止思考：置中断标志，流循环下个 chunk 退出，已收内容照常入史"""
        self._abort = True
        self._chat_append("brain", "…[中断]\n")

    def _chat_send(self):
        if self._streaming:  # 防重入：流式中连发会让两轮流式并发交错污染 hist
            return self._set_status("主脑流式中，稍候再发", err=True)
        q = self.e_chat.get().strip()
        if not q:
            return
        self.e_chat.delete(0, "end")
        self._brain_round(q)

    def _brain_round(self, q, auto=False):
        """一轮主脑对话（流式→入史→动作块执行）；auto=True 为 autopilot 巡检，免确认"""
        self._abort = False  # 1004 修复：上轮"停止思考"残留置位会让本轮首个 chunk 即断→空回复误报离线
        self._url_now = self.e_url.get().strip()  # 主线程预取（动作块在 work 线程执行，不摸 Tk 控件）
        self.hist.append({"role": "user", "content": q})
        self._chat_append("you", f"{'[AUTO]' if auto else '[你]'} {q}\n")
        self._chat_append("brain", "[主脑] ")
        self._streaming = True  # 主线程置位（防重入零竞态窗口），work 线程只负责收尾复位
        # 真流式：work 线程每 chunk 直接 after(0) 插入（逐 token 上屏，与终端 chat 同级顺滑）
        self._stream_full = []
        def work():
            reply, err = None, None
            try:
                msgs = [{"role": "system", "content": self._brain_system()}] + self.hist[-8:]
                req = urllib.request.Request(self.brain_url,
                    data=json.dumps({"messages": msgs, "temperature": 0.4,
                                     "stream": True, "model": "bonsai"}).encode(),
                    headers={"Content-Type": "application/json"})
                resp = urllib.request.urlopen(req, timeout=300)
                for raw in resp:
                    if self._abort:  # 停止思考：已收内容截断收场
                        break
                    if not raw.startswith(b"data: "):
                        continue
                    payload = raw[6:].strip()
                    if payload == b"[DONE]":
                        break
                    try:
                        delta = json.loads(payload)["choices"][0].get("delta", {})
                    except json.JSONDecodeError:
                        continue
                    think, text = delta.get("reasoning_content"), delta.get("content")
                    if think:
                        self.root.after(0, self._chat_insert, think, "think")
                    if text:
                        self._stream_full.append(text)
                        self.root.after(0, self._chat_insert, text, ())
                reply = "".join(self._stream_full).strip()
            except Exception as e:
                err = str(e)
            # 1004 修复：动作块在 work 线程执行（sh 可阻塞 60s，原在主线程 apply 里会冻死 UI）；
            # [执行N] 输出经 after 转主线程，入队先于 apply，顺序有保证
            # 1004 修复2：一块内多行 JSON 也按序执行（原正则整块单 loads 必炸"动作块解析失败"）；
            # 单条执行异常不断串（报错回传主脑自纠），apply 永远入队——防 _streaming 卡死锁 UI
            results = None
            if reply:
                self.hist.append({"role": "assistant", "content": reply})
                cmds = _parse_cmds(reply)
                if cmds:
                    results = []
                    for i, cmd in enumerate(cmds, 1):
                        try:
                            result = self._exec_warroom_cmd(cmd, auto=auto)
                        except Exception as e:
                            result = f"执行异常: {e}"
                        results.append(f"({i}) {result}")
                        self.root.after(0, self._chat_append, "brain", f"\n[执行{i}] {result}\n")
            def apply():
                self._streaming = False
                if reply:
                    if results is not None:
                        if auto:
                            self._auto_last, self._auto_fail = "；".join(results), 0
                        self._chat_append("brain", "\n")
                    else:
                        if auto:
                            self._auto_last, self._auto_fail = "无动作", 0
                        self._chat_append("brain", "\n\n")
                elif self._abort:  # 1004 修复：首个 chunk 前即中断≠主脑离线
                    self._chat_append("brain", "\n[已中断]\n\n")
                else:
                    if auto:
                        self._auto_fail += 1
                        if self._auto_fail >= 5:  # 无人值守护栏：主脑连续失联关 autopilot
                            self._auto_on = False
                            self.btn_auto.config(text="autopilot 关", bg="#3a3f47", fg=FG)
                            self._chat_append("brain", "\n[系统] autopilot 连续 5 次失联，自动关闭。\n")
                    self._chat_append("brain", f"\n[错误] {self.brain_now} 不在线: {err}\n\n")
                self.chat.see("end")
            self.root.after(0, apply)
        threading.Thread(target=work, daemon=True).start()

    def _chat_append(self, tag, text):
        self.chat.config(state="normal")
        self.chat.insert("end", text, tag)
        self.chat.see("end")
        self.chat.config(state="disabled")

    def _chat_insert(self, text, tag):
        """流式单 chunk 直插（after(0) 主线程回调），tag 为空元组时按默认色"""
        self.chat.config(state="normal")
        self.chat.insert("end", text, tag if tag else ())
        self.chat.see("end")
        self.chat.config(state="disabled")

if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
