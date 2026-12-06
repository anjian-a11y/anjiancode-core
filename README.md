# anjiancode

本地 agent 全生态：LLM 编排 + 三主力引擎（Qwen4-35B strata / Qwen3.8-27B llama-server / bonsai2.5 prism）+ 机械闸 harness + 本地检索库（rag_code / rag_vec）。

本仓是 `~/lrn/ai/` 目录中**自研代码**的快照，不含第三方克隆仓、模型权重、索引数据和运行产物。

## 从哪开始

| 想做的事 | 入口 |
|---|---|
| 跑一次 agent 任务 | `python3 bonsai_agent.py` → TTY 里直接输入任务句（Ctrl+C 打断可续想） |
| 图形界面 | `python3 agent_gui.py` |
| 终端多会话管理器 | `python3 agent_tui.py` |
| 打靶一轮 | `./run.sh <目标URL>`（`ENGINE=api` 走中转站，见下方 `api.env`） |
| 本地检索 | `python3 ask_md.py "中文问题"` |
| 技能 / 记忆沉淀 | `harvest_skill.py`（写 `agent_skills/`）、`harvest_blackboard.py`（写 `agent_mem/`） |
| 评测 | `bench.py` / `agent_eval.py` / `swe_bonsai.py` |
| 看板 / 值守 | `dashboard.py` / `llm_watch.py` / `ecosystem_health.py` |
| 反向入口（按功能找文件） | `rev_tool.py`（逆向）、`rag_push.py`（入库）、`swarm_master.py`（多进程扫描） |

## 终端 TUI（推荐日常使用）

`agent_tui.py` 是 agent 的终端 TUI，把「多会话管理」做成了列表 + 对话两层结构，适合日常同时开多条任务线。

### 启动

```sh
python3 agent_tui.py
```

需要同目录下存在 `bonsai_agent.py`（TUI 为每个会话拉起一个 `bonsai_agent.py` 子进程，通过 `--ctl` unix socket 与之通信）。

### 会话模型

- **会话 = 独立子进程**，后台常驻；每个会话有自己的上下文与任务队列。
- **离开会话不中断任务**：从对话层退回列表时，该会话的进程与正在跑的任务继续执行。
- **重进即续跑**：再次进入同一会话，用的是该会话当前的完整上下文，不会丢历史。
- **列表层 ESC 弹确认退出**：确认退出 = 暂停全部会话（子进程挂起，不是丢弃）。

### 主要按键

| 按键 | 作用 |
|---|---|
| 回车 | 进入会话 / 提交输入的任务 |
| ESC | 逐级返回（对话 → 子菜单 → 列表） |
| Tab | 进入块选择模式：上下键切换选中块，`r` 展开 think / 命令块，`e` 收起 |
| Ctrl+C | 只中断当前任务，不退出 TUI |

屏面包括：列表 / 对话 / 子菜单 / 进度 / 规则 / 模型 / 模型配置 / 技能 / 技能正文。

### TTY 内 `/` 命令

在对话屏里以 `/` 或 `.` 开头输入：

- `/use <技能名> <任务…>` —— 调用技能（技能正文拼进本次任务提示）；`/use ` 后按名字过滤候选技能
- `/goal <任务…>` —— 以 goal 框架跑本条（同会话上下文）；单独 `/goal` = 下一条消息用 goal 框架
- `/skills`（等价 `./`）—— 进入技能管理界面
- `.model` —— 切换 / 添加模型；`.help` —— 快捷键说明

### 实时状态行

底部状态行实时显示：ctx token 用量与占比、缓存命中情况、decode 速度、当前轮次。

## 目录

| 路径 | 内容 |
|---|---|
| `bonsai_agent.py` | agent 主体（编排循环、工具调用、机械闸 harness、判官接线） |
| `agent_tui.py` | agent 的终端 TUI：多会话管理（每个会话一个 `bonsai_agent.py` 子进程，走 `--ctl` unix socket），离开会话只回列表、进程与任务继续跑，重进用该会话当前完整上下文续跑；屏：列表/对话/子菜单/进度/规则/模型/模型配置/技能/技能正文；ESC 逐级返回；实时显示 ctx 用量与 decode 速度；Tab 块选择模式（think/命令块折叠展开）；Ctrl+C 只中断当前任务不退出 |
| `bonsai_coder.py` / `agent_server.py` / `agent_gateway.py` | 编码分体 / 常驻服务 / 网关 |
| `agent_gui.py` / `zcode_appserver.py` / `warroom_gui.py` | GUI 与服务端入口 |
| `attack.py` / `check.py` / `run.sh` / `prescan.sh` / `target*.py` | 打靶主链（攻击循环、校验、发车、目标适配） |
| `swarm_master.py` / `swarm_web.py` / `swarm.sh` | 多进程扫描编排 |
| `rev_tool.py` / `binrek.py` / `deobf.py` / `wafmaze.py` / `sqlstrik.py` | 逆向 / 二进制识别 / 反混淆 / 防护绕行 |
| `ask_md.py` / `rag_push.py` / `rag_query_expand.py` / `skill_vec_build.py` | 本地检索库（rag_code / rag_vec / 技能向量） |
| `blackboard.py` / `mem_proxy.py` / `harvest_skill.py` / `keep_abilities.py` | 记忆板与经验回灌 |
| `distill*.py` / `prompt_ab.py` / `prompt_evolve.py` | 轨迹蒸馏与提示词迭代 |
| `bench.py` / `autotest.py` / `agent_eval.py` / `swe_bonsai.py` / `capability_curve.py` | 评测与能力曲线 |
| `llamasrv_*.sh` / `llm27_kill.sh` / `serve_offsec.sh` / `run_host.sh` | 各引擎启动档 |
| `dashboard.py` / `llm_watch.py` / `ecosystem_health.py` / `fail_watch.py` | 值守与看板 |
| `comfy_gen.py` / `pxv_*.py` / `hsr_*.py` / `wallpaper_*.py` | 生图 / 抓取 / 壁纸流水线 |
| `agent_skills/` | 沉淀的技能卡（markdown） |
| `agent_mem/` | 会话记忆卡（markdown） |
| `assets/` | 攻击载荷词表与素材 |

## 部署位置

代码按 `~/lrn/ai/` 布局编写：

- Python 中的路径统一写成 `os.path.expanduser("~/...")`，随 `$HOME` 自动展开，无需改；
- Shell 中的 `~/...` 由 bash 展开；
- 若要整体挪到别处，改各脚本顶部的常量（`AI = ...`、`RUN = ...`、`P = ...` 之类）即可。

## 配置（均不入库，需自行创建）

1. `api.env`（放在本目录，`run.sh` 会自动 source；存在 key 时默认走中转站引擎）：

```sh
ATTACK_API_KEY=sk-xxxxxxxx          # OpenAI 兼容中转站 key
LLAMA_BASE=https://your-gateway/v1  # 网关地址
ATTACK_MODEL=your-model-name
ATTACK_MODEL_LADDER=model-a,model-b # 预检失败时按序降档（可选）
```

2. `.gateway_token` —— 本地网关的访问令牌，代码按需读取。

3. `~/bin/llm` —— 引擎切换壳（`llm start|stop|switch|status <引擎>`），需自行实现或删掉相关调用。

4. `KO_SALT_MAP` —— 目标站前端签名盐映射，格式 `域名=盐,域名2=盐2`（attack.py 读环境变量，仓内不写死）。

5. 外部依赖：
- llama-server 三档：qwen4 用 strata（`~/.local/share/strata`）、27B 用 llama.cpp-dspine 自编译、bonsai2.5 用 llama-prism；
- 嵌入/重排服务（`llamasrv_bge.sh` / `llamasrv_qwen3emb.sh` / `llamasrv_rerank.sh`，默认端口 18088/18091）；
- 安全工具：ffuf、nuclei、sqlmap、nmap、jadx、uncompyle6、radare2、binwalk、frida、mitmdump（装在 `~/lrn/tools/bin`，`attack.py` 会把它塞进 PATH）；
- 本地代理默认 `http://127.0.0.1:17891`，按需改各脚本中的代理常量。

## 依赖

Python 3.10+；常用第三方：`requests`、`numpy`、`sqlite3`（标准库）、`torch`（仅训练/评测脚本）。

## 说明

打靶 / 逆向相关代码仅用于自有靶场与授权测试。生成内容只在本机运行，不含任何线上凭据——原工作目录里的 `api.env`、`.gateway_token` 与各类 key 均未收录。

目标站域名、后端地址、签名盐、已枚举账号在仓内统一替换为 `example.com` / `example.org` / `target` 占位；实际使用时按 `api.env` + `KO_SALT_MAP` 注入。