"""Terminal-Bench/Harbor 适配套件（1031）：bonsai_agent 单文件装进任务容器无人值守跑题。

路线=Installed agent（vs External agent）：bonsai_agent 的 bash/file/edit 全走容器内
原生路径，零 patch；模型端点经宿主 socat 桥（192.168.x.x:18087）容器内直达。
AGT_BASE/BONSAI_* 全是 bonsai_agent.py 现成环境变量参数化，无需改主文件。

跑法（tb_venv）：
  harbor run -d terminal-bench@2.1 --agent-import-path tb_bonsai:BonsaiTB \
      -i "<task-name>" --agent-timeout-multiplier 3
"""
import os
import shlex
import uuid
from pathlib import Path

from harbor.agents.installed.base import BaseInstalledAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

BONSAI_SRC = Path(os.environ.get("TB_BONSAI_SRC", os.path.expanduser("~/lrn/ai/bonsai_agent.py")))
BONSAI_DST = "/installed-agent/bonsai_agent.py"
# 宿主 socat 桥（18087 已从 127.0.0.1 桥到局域网口）；容器经 docker 网桥直达
HOST_IP = os.environ.get("TB_HOST_IP", "192.168.x.x")
AGT_BASE = os.environ.get("TB_AGT_BASE", f"http://{HOST_IP}:18087")

# 容器环境纠偏前缀：SYS 里烙的是宿主机坐标（127.0.0.1 代理/本地服务名），
# 容器内全部失真——一段前缀把网络与服务地图拉直，比改 SYS 干净
_ENV_PREAMBLE = (
    "[环境提示] 你在一个隔离 Docker 容器里完成本任务，与你的常规环境不同：\n"
    f"- 联网：直连即可；若需代理，代理地址是 http://{HOST_IP}:17891"
    "（不是 127.0.0.1:17891，容器内 127.0.0.1 无服务）\n"
    "- 你的记忆库/rag 检索/本地服务（hindsight/bge/12393 等）在容器内均不存在，"
    "调了只会 command not found，直接用容器内工具干\n"
    "- 只交付本任务要求的产物，任务说明如下\n\n"
)


class BonsaiTB(BaseInstalledAgent):
    """bonsai_agent 的 Terminal-Bench 壳。"""

    @staticmethod
    def name() -> str:
        return "bonsai-agent"

    def version(self) -> str | None:
        return "1.0"

    def get_version_command(self) -> str | None:
        return None  # 免容器内版本探测（镜像各异，探测纯噪声）

    async def install(self, environment: BaseEnvironment) -> None:
        # python3 兜底：TB 镜像大多自带，缺则 apt 装（allow_internet 任务才走得通）
        await self.exec_as_root(
            environment,
            command=(
                "command -v python3 >/dev/null 2>&1 || "
                "(apt-get update -qq && apt-get install -yqq python3)"
            ),
        )
        await environment.upload_file(BONSAI_SRC, BONSAI_DST)
        await self.exec_as_root(
            environment, command=f"chmod 755 {shlex.quote(BONSAI_DST)}"
        )

    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        hd = f"TB_TASK_{uuid.uuid4().hex[:12]}"
        cmd = (
            "set -e\n"
            f"cat > /tmp/tb_task.md << '{hd}'\n{_ENV_PREAMBLE}{instruction}\n{hd}\n"
            f'AGT_BASE={shlex.quote(AGT_BASE)} AGT_MODEL=bonsai '
            f"BONSAI_PREWARMED=1 BONSAI_SESS_DIR=/tmp/bsess "
            f"python3 {BONSAI_DST} -a \"$(cat /tmp/tb_task.md)\" "
            f'-w "$PWD" -t 300 2>&1 | tee /logs/agent/bonsai.log\n'
        )
        # bonsai goal 模式正常收程 rc=0；非零=agent 崩，由基类抛
        # NonZeroAgentExitCodeError 走 harbor 重试策略
        await self.exec_as_agent(environment, command=cmd)

    def populate_context_post_run(self, context: AgentContext) -> None:
        # bonsai 事件流留在容器 /logs/agent/bonsai.log（harbor 自动回捞 logs 目录）；
        # token 计数等榜单字段不伪造，留空
        pass
