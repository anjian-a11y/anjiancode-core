#!/usr/bin/env python3
import os
"""Agent 指挥台 · Bonsai Agent GUI
桌面图形界面，面向 llm agent 会话管理/任务启动/实时输出/ctx 监控。
参考 warroom_gui.py 架构，功能面：
  - 会话列表（新建/续接/删除）
  - 任务执行（goal 模式 + 验收）
  - 实时控制台输出
  - ctx 水位监控
  - 历史搜索
  - 模型切换
"""
import json, os, re, signal, subprocess, sys, threading, time
from datetime import datetime
from pathlib import Path
from tkinter import *
from tkinter import ttk, messagebox, scrolledtext

SESS_DIR = Path.home() / ".bonsai_agent" / "sessions"
LOG_DIR = Path.home() / ".bonsai_agent" / "logs"
LLM = os.path.expanduser("~/bin/llm")
HOME = Path.home()

# ── 颜色 ──
BG      = "#0d1117"
FGR     = "#c9d1d9"
ACC     = "#58a6ff"
RED     = "#ff3b30"
GRN     = "#339af7"
AMBER   = "#ff9500"
DIM     = "#484f58"
PANEL   = "#161b22"
CODE    = "#0d1117"
SEL     = "#1f2833"

class AgentGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Agent 指挥台 · Bonsai Agent GUI")
        self.root.geometry("1200x720")
        self.root.minsize(900, 500)
        self.root.configure(bg=BG)
        self.running = False
        self.proc = None
        self.sess_id = None
        self._build()
        self.load_sessions()
        self._poll_status()
        self._poll_time()
        self._poll_log()

    def _build(self):
        # ── 顶栏 ──
        top = Frame(self.root, bg=BG, height=44)
        top.pack(fill=X, padx=8, pady=(4, 2))
        top.pack_propagate(False)

        self.eng_lbl = Label(top, text="● 引擎", fg=DIM, bg=BG, font=("Helvetica", 10))
        self.eng_lbl.pack(side=LEFT, padx=(0, 12))
        self.model_lbl = Label(top, text="● 模型", fg=DIM, bg=BG, font=("Helvetica", 10))
        self.model_lbl.pack(side=LEFT, padx=(0, 12))
        self.cwd_lbl = Label(top, text="● 目录", fg=DIM, bg=BG, font=("Helvetica", 10))
        self.cwd_lbl.pack(side=LEFT, padx=(0, 12))

        self.model_var = StringVar(value="")
        self.model_combo = ttk.Combobox(top, textvariable=self.model_var, width=18, state="readonly")
        self.model_combo.pack(side=LEFT, padx=(0, 8))
        self.model_combo.bind("<<ComboboxSelected>>", self.on_model_select)

        self.run_btn = Button(top, text="▶ 运行", command=self.run_agent,
            bg=GRN, fg="white", activebackground="#2563eb", activeforeground="white",
            relief=FLAT, padx=10, pady=3, font=("Helvetica", 11, "bold"))
        self.run_btn.pack(side=LEFT, padx=(8, 0))

        self.stop_btn = Button(top, text="■ 停止", command=self.stop_agent,
            bg=RED, fg="white", activebackground="#dc2626", activeforeground="white",
            relief=FLAT, padx=10, pady=3, font=("Helvetica", 11, "bold"))
        self.stop_btn.pack(side=LEFT, padx=(8, 0))
        self.stop_btn.config(state=DISABLED)

        self.time_lbl = Label(top, text="", fg=DIM, bg=BG, font=("Helvetica", 10))
        self.time_lbl.pack(side=RIGHT, padx=(8, 0))

        # ── 主区 ──
        main = Frame(self.root, bg=BG)
        main.pack(fill=BOTH, expand=True, padx=8, pady=(0, 4))

        # ── 左栏 ──
        left = Frame(main, bg=BG, width=280)
        left.pack(side=LEFT, fill=Y, padx=(0, 8))
        left.pack_propagate(False)

        self.sess_frame = Frame(left, bg=BG)
        self.sess_frame.pack(fill=BOTH, expand=True)

        self.sess_list = Listbox(self.sess_frame, bg=CODE, fg=FGR,
            selectbackground=ACC, selectforeground="white",
            font=("Helvetica", 10), highlightthickness=0, width=22, height=10, bd=0)
        self.sess_list.pack(fill=X, padx=4, pady=(4, 2))
        self.sess_list.bind("<Button-1>", self.on_sess_select)

        btn_frame = Frame(left, bg=BG)
        btn_frame.pack(fill=X, padx=4, pady=(2, 4))
        self.new_btn = Button(btn_frame, text="新建", command=self.new_session,
            bg=GRN, fg="white", relief=FLAT, padx=8, pady=2, font=("Helvetica", 10))
        self.new_btn.pack(side=LEFT, padx=(0, 4))
        self.del_btn = Button(btn_frame, text="删除", command=self.del_session,
            bg=RED, fg="white", relief=FLAT, padx=8, pady=2, font=("Helvetica", 10))
        self.del_btn.pack(side=LEFT, padx=(0, 4))
        self.ctx_btn = Button(btn_frame, text="ctx", command=self.show_ctx,
            bg=AMBER, fg="white", relief=FLAT, padx=8, pady=2, font=("Helvetica", 10))
        self.ctx_btn.pack(side=LEFT, padx=(0, 4))

        # 任务输入
        task_frame = Frame(left, bg=BG)
        task_frame.pack(fill=X, padx=4, pady=(4, 4))
        Label(task_frame, text="任务:", fg=DIM, bg=BG, font=("Helvetica", 10)).pack(anchor=W)
        self.task_input = Text(task_frame, height=4, bg=CODE, fg=FGR,
            font=("Helvetica", 10), bd=0, relief=SUNKEN)
        self.task_input.pack(fill=X, pady=(2, 0))
        tb_frame = Frame(task_frame, bg=BG)
        tb_frame.pack(fill=X, pady=(4, 0))
        self.run_task_btn = Button(tb_frame, text="▶ 执行", command=self.run_task,
            bg=GRN, fg="white", relief=FLAT, padx=8, pady=2, font=("Helvetica", 10))
        self.run_task_btn.pack(side=LEFT, padx=(0, 4))
        self.accept_btn = Button(tb_frame, text="验收", command=self.run_task_accept,
            bg=AMBER, fg="white", relief=FLAT, padx=8, pady=2, font=("Helvetica", 10))
        self.accept_btn.pack(side=LEFT, padx=(0, 4))

        # ── 右栏 Notebook ──
        right = Frame(main, bg=BG)
        right.pack(side=LEFT, fill=BOTH, expand=True)

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except:
            pass
        style.configure("AgentStyle.TNotebook", background=BG, foreground=FGR, bordercolor=DIM)
        style.configure("AgentStyle.TNotebook.Tab", background=PANEL, foreground=FGR,
            font=("Helvetica", 10, "bold"), padding=(8, 4))
        style.map("AgentStyle.TNotebook.Tab",
            background=[("active", ACC), ("selected", ACC)],
            foreground=[("active", "white"), ("selected", "white")])

        # 控制台
        console_frame = Frame(right, bg=BG)
        self.console_text = scrolledtext.ScrolledText(console_frame, bg=CODE, fg=FGR,
            font=("Helvetica", 10), wrap=WORD, bd=0, relief=SUNKEN, height=20)
        self.console_text.pack(fill=BOTH, expand=True, padx=4, pady=4)
        self.console_text.configure(state=DISABLED)

        # 状态
        status_frame = Frame(right, bg=BG)
        self.status_text = scrolledtext.ScrolledText(status_frame, bg=CODE, fg=FGR,
            font=("Helvetica", 10), wrap=WORD, bd=0, relief=SUNKEN, height=20)
        self.status_text.pack(fill=BOTH, expand=True, padx=4, pady=4)
        self.status_text.configure(state=DISABLED)

        # 历史
        hist_frame = Frame(right, bg=BG)
        hist_input = Frame(hist_frame, bg=BG)
        hist_input.pack(fill=X, padx=4, pady=(4, 2))
        self.hist_input = Entry(hist_input, bg=CODE, fg=FGR, font=("Helvetica", 10), width=40)
        self.hist_input.pack(side=LEFT, padx=(0, 4))
        self.hist_btn = Button(hist_input, text="搜索", command=self.search_history,
            bg=ACC, fg="white", relief=FLAT, padx=8, pady=2, font=("Helvetica", 10))
        self.hist_btn.pack(side=LEFT)
        self.hist_text = scrolledtext.ScrolledText(hist_frame, bg=CODE, fg=FGR,
            font=("Helvetica", 10), wrap=WORD, bd=0, relief=SUNKEN, height=18)
        self.hist_text.pack(fill=BOTH, expand=True, padx=4, pady=(0, 4))
        self.hist_text.configure(state=DISABLED)

        self.notebook = ttk.Notebook(right, style="AgentStyle.TNotebook")
        self.notebook.pack(fill=BOTH, expand=True, padx=(0, 4))
        self.notebook.add(console_frame, text="  控制台  ")
        self.notebook.add(status_frame, text="  状态  ")
        self.notebook.add(hist_frame, text="  历史  ")

        # ── 底部日志 ──
        bottom = Frame(self.root, bg=BG, height=80)
        bottom.pack(fill=X, padx=8, pady=(0, 4))
        bottom.pack_propagate(False)
        self.log_text = scrolledtext.ScrolledText(bottom, bg=CODE, fg=DIM,
            font=("Helvetica", 9), wrap=WORD, bd=0, relief=SUNKEN, height=3)
        self.log_text.pack(fill=BOTH, expand=True, padx=4, pady=(2, 0))
        self.log_text.configure(state=DISABLED)

    # ── 会话管理 ──
    def load_sessions(self):
        self.sess_list.delete(0, END)
        self.sess_id = None
        if not SESS_DIR.exists():
            return
        sessions = sorted(SESS_DIR.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
        for s in sessions[:20]:
            if s.is_dir():
                name = s.name
                last = s / "last.json"
                if last.exists():
                    try:
                        d = json.loads(last.read_text())
                        cwd = d.get("cwd", "")
                        if cwd:
                            name += f"  {cwd}"
                    except:
                        pass
                self.sess_list.insert(END, name)
        # 尝试加载当前会话
        last = SESS_DIR / "last.json"
        if last.exists():
            try:
                d = json.loads(last.read_text())
                self.sess_id = d.get("cwd", "")
                self.cwd_lbl.config(text="● " + (self.sess_id or "—"))
            except:
                pass

    def on_sess_select(self, e):
        sel = self.sess_list.curselection()
        if not sel:
            return
        name = self.sess_list.get(sel[0])
        # 从名字提取 session id
        sid = name.split("  ")[0]
        if sid and sid != "":
            self.sess_id = sid
            self.cwd_lbl.config(text="● " + sid)

    def new_session(self):
        self.sess_id = None
        self.cwd_lbl.config(text="● 新建")
        self.load_sessions()

    def del_session(self):
        sel = self.sess_list.curselection()
        if not sel:
            return
        name = self.sess_list.get(sel[0])
        sid = name.split("  ")[0]
        if not sid:
            return
        p = SESS_DIR / sid
        if not p.exists():
            return
        if not messagebox.askyesno("删除会话", f"确定删除会话 {sid}？"):
            return
        import shutil
        shutil.rmtree(p, ignore_errors=True)
        self.load_sessions()

    # ── 模型 ──
    def load_models(self):
        """从 llm 脚本解析模型别名表（ds41/ultra550/mimo/longcat/beam/kilo）"""
        try:
            llm_path = os.path.expanduser("~/bin/llm")
            with open(llm_path, encoding="utf-8") as f:
                content = f.read()
            # 匹配别名行: alias) M=model_name ...
            aliases = re.findall(r'(\w+)\)\s+M=([^:]+)', content)
            models = [a for a, _ in aliases]
            if models:
                self.model_combo["values"] = models
                if not self.model_var.get():
                    self.model_var.set(models[0])
                self.model_lbl.config(text="● 模型 " + models[0], fg=ACC)
        except Exception as e:
            pass

    def on_model_select(self, e):
        m = self.model_var.get()
        if m:
            subprocess.run([LLM, "switch", m], capture_output=True, text=True, timeout=10)
            self.model_lbl.config(text="● 模型 " + m, fg=ACC)

    # ── 运行 ──
    def run_agent(self):
        if self.running:
            return
        task = self.task_input.get("1.0", END).strip()
        if not task:
            messagebox.showwarning("任务", "请输入任务")
            return
        cmd = [LLM, "agent", "-a", task]
        m = self.model_var.get()
        if m:
            cmd.insert(1, m)
        self._start_agent(cmd)

    def run_task(self):
        if self.running:
            return
        task = self.task_input.get("1.0", END).strip()
        if not task:
            messagebox.showwarning("任务", "请输入任务")
            return
        cmd = [LLM, "agent", "-a", task]
        m = self.model_var.get()
        if m:
            cmd.insert(1, m)
        self._start_agent(cmd)

    def run_task_accept(self):
        if self.running:
            return
        task = self.task_input.get("1.0", END).strip()
        if not task:
            messagebox.showwarning("任务", "请输入任务")
            return
        cmd = [LLM, "agent", "-a", task, "-A", "echo ok"]
        m = self.model_var.get()
        if m:
            cmd.insert(1, m)
        self._start_agent(cmd)

    def _start_agent(self, cmd):
        self.console_text.configure(state=NORMAL)
        self.console_text.insert(END, f"$ {' '.join(cmd)}\n\n")
        self.console_text.see(END)
        self.console_text.configure(state=DISABLED)
        self.running = True
        self.run_btn.config(state=DISABLED)
        self.stop_btn.config(state=NORMAL)
        self.stop_btn.config(state=NORMAL)
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, cwd=HOME)
        self._read_proc()

    def _read_proc(self):
        def read():
            lines = []
            try:
                for line in self.proc.stdout:
                    lines.append(line)
            except:
                pass
            try:
                self.proc.wait()
            except:
                pass
            rc = self.proc.returncode
            self.root.after(0, lambda ls=lines, r=rc: self._proc_done(ls, r))
        t = threading.Thread(target=read, daemon=True)
        t.start()

    def _proc_done(self, lines, rc):
        for line in lines:
            self._append_console(line)
            self._append_log(line)
        self._on_proc_done(rc)

    def _on_proc_done(self, rc):
        self.console_text.configure(state=NORMAL)
        self.console_text.insert(END, f"\n[exit {rc}]\n")
        self.console_text.see(END)
        self.console_text.configure(state=DISABLED)
        self.running = False
        self.run_btn.config(state=NORMAL)
        self.stop_btn.config(state=DISABLED)
        self.proc = None

    def stop_agent(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait()
            self._on_proc_done(130)

    # ── 输出 ──
    def _append_console(self, line):
        self.console_text.configure(state=NORMAL)
        self.console_text.insert(END, line)
        self.console_text.see(END)
        self.console_text.configure(state=DISABLED)

    def _append_log(self, line):
        self.log_text.configure(state=NORMAL)
        self.log_text.insert(END, line)
        self.log_text.see(END)
        self.log_text.configure(state=DISABLED)

    # ── 状态 ──
    def show_ctx(self):
        try:
            out = subprocess.run([LLM, "rdctx"], capture_output=True, text=True, timeout=10)
            self.status_text.configure(state=NORMAL)
            self.status_text.delete("1.0", END)
            self.status_text.insert(END, out.stdout + out.stderr)
            self.status_text.see(END)
            self.status_text.configure(state=DISABLED)
        except Exception as e:
            self.status_text.configure(state=NORMAL)
            self.status_text.delete("1.0", END)
            self.status_text.insert(END, f"错误: {e}\n")
            self.status_text.configure(state=DISABLED)

    def search_history(self):
        q = self.hist_input.get().strip()
        if not q:
            return
        try:
            out = subprocess.run([LLM, "ragsess", q], capture_output=True, text=True, timeout=15)
            self.hist_text.configure(state=NORMAL)
            self.hist_text.delete("1.0", END)
            self.hist_text.insert(END, out.stdout + out.stderr)
            self.hist_text.see(END)
            self.hist_text.configure(state=DISABLED)
        except Exception as e:
            self.hist_text.configure(state=NORMAL)
            self.hist_text.delete("1.0", END)
            self.hist_text.insert(END, f"错误: {e}\n")
            self.hist_text.configure(state=DISABLED)

    # ── 轮询 ──
    def _poll_status(self):
        try:
            out = subprocess.run([LLM, "status"], capture_output=True, text=True, timeout=5)
            lines = out.stdout.strip().split("\n")
            eng = "● 引擎 " + lines[0].strip() if lines else "● 引擎 —"
            self.eng_lbl.config(text=eng, fg=GRN if "up" in lines[0].lower() else DIM)
        except:
            pass
        self.root.after(5000, self._poll_status)

    def _poll_time(self):
        self.time_lbl.config(text=datetime.now().strftime("%H:%M:%S"))
        self.root.after(1000, self._poll_time)

    def _poll_log(self):
        # 轮询日志文件
        try:
            if LOG_DIR.exists():
                logs = sorted(LOG_DIR.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
                if logs:
                    log = logs[0]
                    size = log.stat().st_size
                    if size > 0:
                        with open(log, "r", errors="replace") as f:
                            lines = f.readlines()[-50:]
                            content = "".join(lines)
                            self.log_text.configure(state=NORMAL)
                            self.log_text.delete("1.0", END)
                            self.log_text.insert(END, content)
                            self.log_text.see(END)
                            self.log_text.configure(state=DISABLED)
        except:
            pass
        self.root.after(3000, self._poll_log)


def main():
    root = Tk()
    app = AgentGUI(root)
    app.load_models()
    root.mainloop()


if __name__ == "__main__":
    main()
