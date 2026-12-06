"""ZCode Protocol "app-server" 模式（H-2 agent 换芯）：把 bonsai 托管成 ZCode desktop
的协议子进程。由 bonsai_agent.py main() 在 argv[0]=="app-server" 时调用 run(bonsai模块)。

协议契约（考据锚点，rag_src/ZCode/ 起算）：
- 传输：LF 分帧 JSON over stdio，写帧 `${JSON.stringify(msg)}\n`（zcodeStdioTransport.ts:86），
  帧边界只认 LF（:62），stdin EOF=正常退出（:154）；console 全引 stderr
  （apps/zcode-cli/packages/cli/src/main.ts:26-28 先例——本模块启动即把 sys.stdout 换到 stderr，
  帧只走捕获的真实 stdout，bonsai 全部 print() 自然落 stderr）。
- 线协议：{method,params,id} 请求-响应 + 通知（zcodeProtocolClient.ts）；未知通知忽略。
- v4 数据面：通知 method="v4/conversation/frame"，params=wire complete 包
  {wireVersion:3,kind:"complete",deliveryKind,logicalFrameId,logicalFrameOrdinal,topic,
  subscriptionId,frame}（wire.ts TopicWireFrame；host 路由校验 zcodeAgentService.ts:2377
  conversationTopicWireCandidateSchema）；frame=ConversationTopicFrame{topic,subscriptionId,
  fromSeq,toSeq,sentAt,payload}（zcode-protocol-v4/transport.ts:172）。
- bonsai events.jsonl 十 kind → v4 row 归宿：digest_zcode_src §9.2 表 A。
- seq 语义直接复用 bonsai 事件 seq（单调续编），frame (fromSeq,toSeq] 与
  load_events(after_seq) 同构（§9.6 同构性表）。
未实现方法一律回 {id, error:{code:-32601}}（官方对旧 CLI method-not-found 有降级容忍，
见 zcodeProtocolMethods 内 @deprecated 注释），未实现清单见 H-2 报告。
"""

import json
import os
import sys
import threading
import time
import uuid

WIRE_VERSION = 3                      # core.ts V4_WIRE_PROTOCOL_VERSION
SNAPSHOT_WINDOW = 60                  # core.ts PROTOCOL_V4_LIMITS.snapshotTailWindowRows
PROVIDER_ID = "local-bonsai"
MODEL_ID = "Ternary-Bonsai-2-27B-PTQ1_0"
CTX_WINDOW = 45056                    # bonsai chat 终档 ctx 顶（AGENTS.md §5）
PUMP_INTERVAL = 0.15

METHOD_CAPS = "runtime/capabilities"
METHOD_CREATE = "session/create"
METHOD_RESUME = "session/resume"
METHOD_READ = "session/read"
METHOD_LIST = "session/list"
METHOD_CLOSE = "session/close"
M_V4 = "v4/conversation/"
CMD_FRAME = "v4/conversation/frame"


def _now():
    return int(time.time() * 1000)


def _preview(text, n=2000):
    t = str(text).strip()
    return {"text": t[:n], "fullText": t[:n],
            "totalLines": t.count("\n") + 1, "totalBytes": len(t.encode("utf-8")),
            "linesEstimated": False}


class _Sub:
    def __init__(self, topic, conn):
        self.topic = topic
        self.conn = conn
        self.sid = f"sub-{uuid.uuid4().hex[:12]}"
        self.ordinal = 0

    def envelope(self, delivery, from_seq, to_seq, payload):
        self.ordinal += 1
        return {"wireVersion": WIRE_VERSION, "kind": "complete", "deliveryKind": delivery,
                "logicalFrameId": str(uuid.uuid4()), "logicalFrameOrdinal": self.ordinal,
                "topic": self.topic, "subscriptionId": self.sid,
                "frame": {"topic": self.topic, "subscriptionId": self.sid,
                          "fromSeq": from_seq, "toSeq": to_seq, "sentAt": _now(),
                          "payload": payload}}


class _Sess:
    def __init__(self, sid, cwd, sys_prompt):
        self.id = sid
        self.cwd = cwd
        # workspace 原样存（create params 给什么回什么）：Host 血统校验按
        # resolveWorkspaceKey(session.workspace) == resolveWorkspaceKey(subscribe params) 比对，
        # workspaceIdentity 存在时 key ≠ workspacePath，回显 cwd 必炸 session-lineage-invalid。
        self.ws = {"workspacePath": cwd, "workspaceKey": cwd}
        self.hist = None                      # EvList，懒建（首个 turn 时 ev_wrap 包段）
        self.sys_prompt = sys_prompt
        self.rows = []                        # v4 rows 内存投影（rowId 升序）
        self.row_id = 0
        self.turn_n = 0
        self.phase = "completedSuccess"       # sessionPhaseSchema
        self.revision = 1
        self.title = ""
        self.proj_seq = 0                     # 已投影事件游标（bonsai event seq，legacy eventSeq 源）
        self.frame_seq = 0                    # 帧水位：每 delta 帧占一位，永不空区间
        self.pending_cmd = ""                 # 在途 sendText 的 commandId（user 投影收口锚）
        self.usage = {"inputTokens": 0, "outputTokens": 0,
                      "cacheReadTokens": 0, "cacheWriteTokens": 0}

    def next_row_id(self):
        self.row_id += 1
        return self.row_id


class AppServer:
    def __init__(self, ns, out):
        self.ns = ns
        self.out = out                        # 帧 write 口（启动前捕获的真实 stdout）
        self.wlock = threading.Lock()
        self.log_epoch = uuid.uuid4().hex
        self.sessions = {}
        self.subs = {}                        # topic → _Sub
        self.sub_lock = threading.Lock()
        self.turn_lock = threading.Lock()     # bonsai run_goal 串行（_GOAL 全局单份）
        self.active = None                    # 事件路由目标（= 正在跑/最近跑的会话）
        self.cmd_cache = {}                   # commandId → ack（commands/query 对账）
        self.ev_cursor = 0                    # ns._events 消费游标
        self.stopped = False

    # ── 传输原语 ──
    def send(self, msg):
        line = json.dumps(msg, ensure_ascii=False) + "\n"
        with self.wlock:
            self.out.write(line)
            self.out.flush()

    def reply(self, rid, result):
        if rid is not None:
            self.send({"id": rid, "result": result})

    def fail(self, rid, code, message):
        if rid is not None:
            self.send({"id": rid, "error": {"code": code, "message": message}})

    def notify(self, method, params):
        self.send({"method": method, "params": params})

    # ── v4 行投影（digest_zcode_src §9.2 表 A）──
    def _row_base(self, sess, ev, turn_id):
        return {"rowId": sess.next_row_id(), "turnId": turn_id,
                "createdAt": int(ev["ts"] * 1000), "createdAtSeq": ev["seq"]}

    def _turn_id(self, sess):
        return f"turn-{sess.turn_n}" if sess.turn_n else "turn-0"

    def project_event(self, sess, ev):
        """一条 bonsai 事件 → 0..2 条 delta。返回 delta 列表（可能为空）。"""
        k, p = ev["kind"], ev.get("payload") or {}
        tid = self._turn_id(sess)
        out = []

        def add(row):
            sess.rows.append(row)
            out.append({"op": "row.appended", "row": row})

        if k == "user":
            sess.turn_n += 1
            tid = f"turn-{sess.turn_n}"
            add({**self._row_base(sess, ev, tid), "kind": "turnHeader", "origin": "userInput",
                 "executionKind": "agent", "state": "running",
                 "startedAt": int(ev["ts"] * 1000)})
            row = {**self._row_base(sess, ev, tid), "kind": "userInput",
                   "text": p.get("content", ""), "origin": "realUser"}
            # renderer v4-store 收口锚：sendText accepted 后按
            # row.sourceCommandId == commandId 判投影已达（conversationProjectionStore.ts
            # hasAcceptedInputProjection），2s 宽限内 miss 即判 silent 触发 recovery——
            # 缺此键 GUI 发话永远不进任务框（stdin 直驱测不到，只有 GUI 消费该锚）。
            if sess.pending_cmd:
                row["sourceCommandId"] = sess.pending_cmd
                sess.pending_cmd = ""
            add(row)
        elif k == "assistant":
            add({**self._row_base(sess, ev, tid), "kind": "assistantText",
                 "text": p.get("content", ""), "state": "complete"})
        elif k == "bash":
            rc = p.get("rc")
            row = {**self._row_base(sess, ev, tid), "kind": "toolCall",
                   "toolCallId": f"bash-{ev['id'][:8]}", "toolName": "Bash",
                   "status": "success" if rc == 0 else "error",
                   "inputText": p.get("cmd", ""),
                   "outputPreview": _preview(p.get("out_tail", "")),
                   "startedAt": int(ev["ts"] * 1000), "endedAt": int(ev["ts"] * 1000)}
            if rc != 0:
                row["error"] = {"code": "bash.nonzero", "message": f"exit={rc}"}
            add(row)
        elif k == "tool":
            if p.get("tool"):
                add({**self._row_base(sess, ev, tid), "kind": "toolCall",
                     "toolCallId": f"tool-{ev['id'][:8]}", "toolName": p["tool"],
                     "status": "success", "inputText": "[原生 tool_call]",
                     "startedAt": int(ev["ts"] * 1000), "endedAt": int(ev["ts"] * 1000)})
            # else: XML 翻译审计（native=False,cmd）——紧随的 bash 事件已覆盖，跳过防双卡
        elif k == "file":
            ap = " append" if p.get("append") else ""
            add({**self._row_base(sess, ev, tid), "kind": "toolCall",
                 "toolCallId": f"file-{ev['id'][:8]}", "toolName": "Write",
                 "status": "success" if p.get("rc") == 0 else "error",
                 "inputText": p.get("path", "") + ap,
                 "outputPreview": _preview(f"{p.get('path','')}{ap} "
                                           f"{p.get('nbytes', 0)} bytes"),
                 "startedAt": int(ev["ts"] * 1000), "endedAt": int(ev["ts"] * 1000)})
        elif k == "edit":
            add({**self._row_base(sess, ev, tid), "kind": "toolCall",
                 "toolCallId": f"edit-{ev['id'][:8]}", "toolName": "Edit",
                 "status": "success" if p.get("rc") == 0 else "error",
                 "inputText": p.get("path", ""),
                 "startedAt": int(ev["ts"] * 1000), "endedAt": int(ev["ts"] * 1000)})
        elif k == "delegate":
            add({**self._row_base(sess, ev, tid), "kind": "subagent",
                 "subagentType": p.get("isolation", "delegate"),
                 "status": "success" if p.get("rc") == 0 else "failed",
                 "summaryText": p.get("task", ""),
                 "startedAt": int(ev["ts"] * 1000), "endedAt": int(ev["ts"] * 1000)})
        elif k == "obs":
            # 回灌归前一张工具卡 outputPreview（表 A obs 行：观察是工具的果）；无卡则独立观察卡
            content = p.get("content", "")
            tgt = next((r for r in reversed(sess.rows)
                        if r["kind"] == "toolCall" and "outputPreview" not in r), None)
            if tgt is not None:
                tgt["outputPreview"] = _preview(content)
                out.append({"op": "row.upserted", "row": tgt})
            else:
                add({**self._row_base(sess, ev, tid), "kind": "toolCall",
                     "toolCallId": f"obs-{ev['id'][:8]}", "toolName": "observation",
                     "status": "success", "inputText": "",
                     "outputPreview": _preview(content),
                     "startedAt": int(ev["ts"] * 1000), "endedAt": int(ev["ts"] * 1000)})
        elif k == "condense":
            add({**self._row_base(sess, ev, tid), "kind": "timelineMarker",
                 "lane": "assistantWork",
                 "marker": {"type": "compact", "origin": "auto", "status": "success"}})
        elif k == "err":
            add({**self._row_base(sess, ev, tid), "kind": "toolCall",
                 "toolCallId": f"err-{ev['id'][:8]}", "toolName": "error", "status": "error",
                 "inputText": p.get("what", ""),
                 "error": {"code": "bonsai.err", "message": str(p.get("err", ""))[:500]},
                 "startedAt": int(ev["ts"] * 1000), "endedAt": int(ev["ts"] * 1000)})
        # kind=="state"：状态键不进行流（表 A state 行），跳过
        if out:
            sess.revision += 1
        return out

    # ── snapshot / control ──
    def _control(self, sess):
        running = sess.phase == "running"
        # stopTargetKind 枚举无 "turn"（stopTargetKindSchema）——官方语义 running=assistant
        # （product-projection.ts:2215）、idle=unknown（projection-state.ts:38）。
        return {"phase": sess.phase, "sessionEnded": False, "canStop": running,
                "stopState": "stoppable" if running else "idle",
                "stopTargetKind": "assistant" if running else "unknown",
                "activeWorks": [], "lastError": None, "apiRetry": None}

    def _availability(self):
        # 与 handle_command 实际能力对齐：rejected 命令声明 false 防误点弹错
        # （actionAvailabilitySchema false 分支必带 reasonCode，驱动禁用态 tooltip）。
        off = {"allowed": False, "reasonCode": "capability.unsupported"}
        return {"fork": off, "compact": {"allowed": True},
                "switchModelConfig": off, "setFollowupMode": {"allowed": True},
                "queueEdit": off, "sendQueuedNow": off,
                "pauseGoal": off, "resumeGoal": off}

    def snapshot(self, sess, seq):
        win = sess.rows[-SNAPSHOT_WINDOW:]
        return {"protocolVersion": 1, "sessionId": sess.id, "logEpoch": self.log_epoch,
                "seq": seq, "revision": sess.revision,
                "control": self._control(sess),
                "availability": self._availability(),
                "inputRouting": {"mode": "startNow"},
                "meta": {"title": sess.title, "titleSource": "default"},
                "config": {"provider": PROVIDER_ID, "model": MODEL_ID, "thought": "disabled",
                           "thoughtLevels": ["disabled"], "followupMode": "queue",
                           "mode": "build"},
                "modelTransition": None,
                "usage": {"contextWindow": {"usedTokens": 0, "maxTokens": CTX_WINDOW,
                                            "autoCompactThresholdTokens": None},
                          "cumulative": dict(sess.usage)},
                "queue": {"items": [], "autoDrain": True},
                "pendingInteractions": [], "pendingCommands": [], "backgroundWorks": [],
                "goal": None, "plan": None,
                "rows": {"window": win, "totalCount": len(sess.rows),
                         "firstRowId": sess.rows[0]["rowId"] if sess.rows else None}}

    def legacy_snapshot(self, sess):
        now = _now()
        return {
            "protocol": {"name": "ZCode Protocol", "version": 1},
            "session": {"sessionId": sess.id,
                        "workspace": dict(sess.ws),
                        "sessionKind": "interactive", "title": sess.title,
                        "mode": "build", "status": "idle",
                        "createdAt": now, "updatedAt": now},
            "settings": {"model": {"current": {"providerId": PROVIDER_ID, "modelId": MODEL_ID},
                                   "available": []},
                         "thoughtLevel": {"enabled": False, "available": []},
                         "mode": {"current": "build"}},
            "projection": {"sessionId": sess.id, "status": "idle", "mode": "build",
                           "turnCount": sess.turn_n, "totalTokenCount": 0,
                           "contextUsed": 0, "contextWindow": CTX_WINDOW,
                           "pendingPermissions": [], "activeToolCalls": [],
                           "backgroundJobs": []},
            "runtime": {"eventSeq": sess.proj_seq, "stateRevision": sess.revision,
                        "pendingRequestIds": []},
            "messages": []}

    def _push_state(self, sess):
        sess.revision += 1
        patch = {"revision": sess.revision, "control": self._control(sess)}
        self._push_deltas(sess, [{"op": "state.updated", "patch": patch}])

    def _push_deltas(self, sess, deltas):
        if not deltas:
            return
        with self.sub_lock:
            subs = [s for t, s in self.subs.items()
                    if t == f"conversation/{sess.id}"]
            # 帧水位独立计数：renderer 规则 2a 静默丢 toSeq<=current.seq 的帧
            # （conversationProjectionStore.ts:725）——state/收口 fixes 帧若搭在
            # (n,n] 空区间上，phase/turnHeader 终态永远到不了 UI。每 delta 帧占一位，
            # fromSeq 恒等于上一帧 toSeq（衔接不变量 :729 fromSeq===current.seq）。
            sess.frame_seq += 1
            frames = [sub.envelope("online", sess.frame_seq - 1, sess.frame_seq,
                                   {"kind": "deltas", "deltas": deltas}) for sub in subs]
        for frame in frames:
            self.notify(CMD_FRAME, frame)

    # ── 事件泵：ns._events → 活跃会话投影 → 订阅者帧 ──
    def pump(self):
        ns = self.ns
        while not self.stopped:
            evs = ns._events[self.ev_cursor:]
            self.ev_cursor += len(evs)
            sess = self.active
            if sess is not None and evs:
                for ev in evs:
                    deltas = self.project_event(sess, ev)
                    sess.proj_seq = ev["seq"]
                    if deltas:
                        self._push_deltas(sess, deltas)
            time.sleep(PUMP_INTERVAL)

    # ── turn 执行（复用 bonsai run_goal，串行闸）──
    def run_turn(self, sess, text):
        ns = self.ns
        if not self.turn_lock.acquire(blocking=False):
            return False
        try:
            self.active = sess
            sess.phase = "running"
            self._push_state(sess)
            if sess.hist is None:
                sess.hist = ns.ev_wrap([{"role": "system", "content": sess.sys_prompt}])
            sess.hist.append({"role": "user", "content": text})
            try:
                sess.hist = ns.run_goal(sess.hist, sess.cwd, 120.0, "")
            except Exception as e:  # noqa: BLE001 崩溃留痕同 main() goal 路径
                ns.emit("err", what="turn_crash", err=repr(e)[:300])
            sess.phase = "completedSuccess"
            # 轮头条收口：未闭合 turnHeader upsert 终态（row.upserted 状态机迁移同构）
            end = _now()
            fixes = []
            for r in sess.rows:
                if r["kind"] == "turnHeader" and r.get("state") == "running":
                    r["state"] = "completedSuccess"
                    r["endedAt"] = end
                    fixes.append({"op": "row.upserted", "row": r})
            self._push_deltas(sess, fixes)
            self._push_state(sess)
            ns.save_sess(sess.hist, sess.cwd)
            return True
        finally:
            self.turn_lock.release()

    def _get_sess(self, params):
        sid = (params or {}).get("sessionId")
        return self.sessions.get(sid)

    # ── 方法分发表 ──
    def dispatch(self, req):
        m, p = req.get("method", ""), req.get("params") or {}
        rid = req.get("id")
        if m == METHOD_CAPS:
            return self.reply(rid, {"independentPlanState": True, "historyFirst": True})
        if m in (METHOD_CREATE, METHOD_RESUME):
            return self.handle_create(rid, p, resume=(m == METHOD_RESUME))
        if m == METHOD_READ:
            sess = self._get_sess(p)
            if sess is None:
                return self.fail(rid, -32602, f"unknown session: {p.get('sessionId')}")
            return self.reply(rid, self.legacy_snapshot(sess))
        if m == METHOD_LIST:
            # 诊断（临时）：Host 血统 walk 的 sessionList 询问——stderr 落 Host 日志可查。
            print(f"[appserver][diag] session/list req workspace={p.get('workspace')} "
                  f"sessionIds={p.get('sessionIds')} -> [[{[(s.id, s.ws) for s in self.sessions.values()]}]]",
                  file=sys.stderr, flush=True)
            return self.reply(rid, {"sessions": [
                self.legacy_snapshot(s)["session"] for s in self.sessions.values()]})
        if m == METHOD_CLOSE:
            return self.reply(rid, {})
        if m.startswith(M_V4):
            return self.dispatch_v4(rid, m, p)
        if m == "v4/command":
            return self.handle_command(rid, p)
        if m == "v4/commands/query":
            return self.handle_commands_query(rid, p)
        if m == "provider/updateAccountConfig":
            # 草稿会话建立路径 Host 会同步 Account Provider 快照到 agent（v4-composer 发送链）。
            # bonsai 引擎自持模型不消费该快照，按官方契约（account-provider-config.ts）回
            # unchanged 回执：receivedRevision 回显 params.revision（string）。
            return self.reply(rid, {"receivedRevision": str(p.get("revision", "")),
                                    "providerCount": 0, "status": "unchanged"})
        if m == "provider/refreshRegistry":
            # 同族轻方法（refreshProviderRegistry 官方形状 {refreshed:true}）。
            return self.reply(rid, {"refreshed": True})
        if m in ("workspace/updateInteractionPreferences", "workspace/updateModelIoPreferences",
                 "workspace/updateOffPeakToolPolicy", "workspace/updateDynamicWorkflowPolicy"):
            # workspace 偏好族 stub：session 视图挂载即调（-32601 会红条拦住会话渲染）。
            # 响应形状照抄各官方 handler（interaction-preferences.ts 等），workspace 原样回显。
            ws_ref = (p or {}).get("workspace")
            if m == "workspace/updateInteractionPreferences":
                pref = (p or {}).get("preferences") or {}
                return self.reply(rid, {"workspace": ws_ref,
                                        "askUserQuestionAutoResolutionEnabled": bool(
                                            pref.get("askUserQuestionAutoResolutionEnabled")),
                                        "snoozedInteractionCount": 0})
            if m == "workspace/updateModelIoPreferences":
                return self.reply(rid, {"workspace": ws_ref,
                                        "fullRetentionEnabled": bool((p or {}).get("fullRetentionEnabled")),
                                        "updatedSessionCount": 0})
            return self.reply(rid, {"workspace": ws_ref, "enabled": bool((p or {}).get("enabled"))})
        return self.fail(rid, -32601, f"Method not found: {m}")

    def handle_create(self, rid, p, resume=False):
        ws = (p or {}).get("workspace") or {}
        print(f"[appserver][diag] session/{'resume' if resume else 'create'} sid={p.get('sessionId')} "
              f"workspace={ws}", file=sys.stderr, flush=True)
        cwd = ws.get("workspacePath") or os.getcwd()
        sid = (p or {}).get("sessionId") or str(uuid.uuid4())
        sess = self.sessions.get(sid)
        if sess is None:
            sess = _Sess(sid, cwd, self.ns.SYS)
            # workspace 整对象逐字收编（workspacePath/workspaceIdentity/remoteSessionId/workspaceKey）：
            # Host 血统校验 resolveWorkspaceKey(session.workspace) 只读 workspaceIdentity
            # （缺失才退 workspacePath，永不读 workspaceKey 字段）——必须原样回显才能与
            # subscribe params 对上，见 _Sess.ws 注释与 zcodeWorkspaceRefSchema（strict 四键）。
            if isinstance(ws, dict) and ws:
                sess.ws = dict(ws)
            self.sessions[sid] = sess
            self.active = sess
        elif resume:
            self.active = sess
        return self.reply(rid, self.legacy_snapshot(sess))

    def dispatch_v4(self, rid, m, p):
        tail = m[len(M_V4):]
        if tail == "subscribe":
            topic = p.get("topic", "")
            sid = topic.split("/", 1)[1] if "/" in topic else ""
            sess = self.sessions.get(sid) or self._ensure_session(topic, p)
            sub = _Sub(topic, None)
            with self.sub_lock:
                self.subs[topic] = sub
            base = (p or {}).get("base")
            mode = "resume" if base and base.get("logEpoch") == self.log_epoch else "snapshot"
            self.reply(rid, {"ack": {"subscriptionId": sub.sid, "mode": mode,
                                     "logEpoch": self.log_epoch}})
            if sess is None:
                # 非会话 topic（sessions-index/…）：只 ACK 不发帧。畸形快照帧会触发 Host
                # syncer frameAssemblyInvalidPayload 重试风暴（1265 万行日志实证）——宁可让
                # 消费方等帧超时降级，也不喂无法解析的载荷。正规空快照形状夜班补。
                return
            frame = sub.envelope("initial", 0, sess.frame_seq,
                                 {"kind": "snapshot", "snapshot": self.snapshot(sess, sess.frame_seq)})
            self.notify(CMD_FRAME, frame)
            return
        if tail == "resync":
            topic = p.get("topic", "")
            with self.sub_lock:
                sub = self.subs.get(topic)
            sess = self.sessions.get(topic.split("/", 1)[1] if "/" in topic else "")
            if sub is None or (sess is None and topic.startswith("conversation/")):
                return self.fail(rid, -32602, f"no subscription: {topic}")
            self.reply(rid, {"ack": {"subscriptionId": sub.sid, "mode": "snapshot",
                                     "logEpoch": self.log_epoch}})
            if sess is None:
                # 同 subscribe：非会话 topic resync 只 ACK 不发帧（防 frameAssembly 风暴）。
                return
            self.notify(CMD_FRAME, sub.envelope("recovery", 0, sess.frame_seq,
                                                {"kind": "snapshot",
                                                 "snapshot": self.snapshot(sess, sess.frame_seq)}))
            return
        if tail == "unsubscribe":
            with self.sub_lock:
                self.subs.pop(p.get("topic", ""), None)
            return self.reply(rid, {})
        if tail == "rowsRange":
            sess = self._get_sess(p)
            if sess is None:
                return self.fail(rid, -32602, f"unknown session: {p.get('sessionId')}")
            before = p.get("beforeRowId")
            rows = [r for r in sess.rows if before is None or r["rowId"] < before]
            limit = max(1, min(int(p.get("limit", 60)), 200))
            rows = rows[-limit:]
            has_more = bool(rows) and sess.rows[0]["rowId"] < rows[0]["rowId"]
            return self.reply(rid, {"rows": rows, "atSeq": sess.frame_seq,
                                    "atRevision": sess.revision,
                                    "atLogEpoch": self.log_epoch, "hasMore": has_more})
        if tail in ("fileChanges", "plans", "backgroundBashOutput", "usage", "workflowRuns"):
            return self.fail(rid, -32601, f"Method not found: {m}")
        return self.fail(rid, -32601, f"Method not found: {m}")

    def handle_commands_query(self, rid, p):
        results = []
        for key in (p or {}).get("commands") or []:
            ack = self.cmd_cache.get((key or {}).get("commandId"))
            results.append({"key": key, "result": ack if ack else "unknown"})
        return self.reply(rid, {"results": results})

    def _ensure_session(self, topic, p):
        sid = topic.split("/", 1)[1] if "/" in topic else str(uuid.uuid4())
        # 只给 conversation/<sid> topic 建会话：sessions-index/… 等订阅 topic 也走这里时
        # 会造出 id=路径字符串的幽灵会话污染 session/list（Host 血统 walk 撞上即 lineage-invalid）。
        if not topic.startswith("conversation/"):
            return None
        ws = (p or {}).get("workspace") or {}
        sess = _Sess(sid, ws.get("workspacePath") or os.getcwd(), self.ns.SYS)
        if isinstance(ws, dict) and ws:
            sess.ws = dict(ws)
        self.sessions[sid] = sess
        self.active = sess
        return sess

    def handle_command(self, rid, p):
        env = p or {}
        ctype, payload = env.get("type"), env.get("payload") or {}
        cid = env.get("commandId") or str(uuid.uuid4())
        sess = self._get_sess(env)

        def ack(status, result=None, reason=None):
            a = {"commandId": cid, "status": status, "revisionAtDecision": 1}
            if result is not None:
                a["result"] = result
            if reason:
                a["reasonCode"] = reason
            self.cmd_cache[cid] = a
            if len(self.cmd_cache) > 512:  # shortcut: 512=官方 idempotencyTablePerSession 上限
                self.cmd_cache.pop(next(iter(self.cmd_cache)))
            return self.reply(rid, a)

        if ctype == "createSession":
            sid = payload.get("sessionId") or str(uuid.uuid4())
            sess = self.sessions.get(sid)
            if sess is None:
                sess = _Sess(sid, os.getcwd(), self.ns.SYS)
                self.sessions[sid] = sess
            self.active = sess
            return ack("accepted", {"type": "createSession", "sessionId": sid})
        if ctype == "sendText":
            if sess is None:
                return ack("rejected", reason="fault.command.sessionUnknown")
            text = payload.get("text", "")
            sess.pending_cmd = cid  # 供 pump user 投影挂 sourceCommandId（v4-store 收口锚）
            threading.Thread(target=self.run_turn, args=(sess, text),
                             daemon=True).start()
            return ack("accepted", {"type": "inputAccepted", "delivery": "startNow",
                                    "inputId": str(uuid.uuid4())})
        if ctype == "renameSession":
            if sess is not None:
                sess.title = payload.get("title", "")
                self._push_state(sess)
            return ack("accepted")
        if ctype == "stop":
            return ack("rejected", reason="not_implemented")  # 断点位：无跨线程中断钩子
        if ctype in ("compact", "deleteSession", "setFollowupMode", "setAutoDrain"):
            return ack("accepted")
        return ack("rejected", reason="not_implemented")

    # ── 主循环：stdin LF 分帧读（zcodeStdioTransport.ts:214-249 同构）──
    def serve(self):
        pump = threading.Thread(target=self.pump, daemon=True)
        pump.start()
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                print(f"[appserver] bad frame dropped: {line[:120]}", file=sys.stderr)
                continue
            if "id" not in msg:            # Host→agent 通知：忽略（无消费需求）
                continue
            try:
                self.dispatch(msg)
            except Exception as e:  # noqa: BLE001 单请求故障不杀连接
                self.fail(msg.get("id"), -32603, f"internal: {repr(e)[:200]}")
        # stdin EOF = 正常退出边界（契约⑤）
        self.stopped = True


def run(ns):
    """ns = bonsai_agent 模块（由 main() 传入，免循环 import）。"""
    real_out = sys.stdout
    sys.stdout = sys.stderr   # 协议帧纯净纪律：bonsai print() 全体落 stderr
    ns._GOAL["on"] = True     # 无人值守语义（同 -a ask：危险闸机械决策，TTY 不存在）
    print(f"[appserver] ZCode Protocol app-server ready (pid={os.getpid()}, "
          f"cwd={os.getcwd()})", file=sys.stderr)
    # ZCode Host 存储启动门禁（zcodeStorageStartupGate.accept，strict 六字段 schema）：
    # env 档声明 supportsStorageStartup 后必须主动发首个合法 startup/storageState 帧，
    # phase=ready 即放行；sequence 单调，之后不再发（门禁拒 sequence<=current 的帧）。
    import uuid
    _ready = {"method": "startup/storageState", "params": {
        "schemaVersion": 1, "attemptId": str(uuid.uuid4()), "sequence": 1,
        "databaseId": "bonsai-session", "databaseKind": "session",
        "phase": "ready", "elapsedMs": 0}}
    real_out.write(json.dumps(_ready, ensure_ascii=False) + "\n")
    real_out.flush()
    AppServer(ns, real_out).serve()
