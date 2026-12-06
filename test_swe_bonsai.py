#!/usr/bin/env python3
import os
"""swe_bonsai 闸族回归测试（dsh-superagent model-surface 同构，1103）：测外部可见
行为不测内部——transient 分类 / draft 转正断点重续 / strip_test_hunks。改码后
`pytest test_swe_bonsai.py -q` 一键回归，防闸行为漂移（当晚缩进 bug/正则误判实证）。"""
import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

AI = Path(os.path.expanduser("~/lrn/ai"))
# stub datasets：swe_bonsai 顶层 import（真跑走 HF 本地缓存，测试环境无此依赖且不应触）
_ds = types.ModuleType("datasets")
_ds.load_dataset = lambda *a, **k: (_ for _ in ()).throw(
    SystemExit("test 不应触数据集加载"))
sys.modules.setdefault("datasets", _ds)
sys.path.insert(0, str(AI))

from swe_bonsai import TRANSIENT_PAT, strip_test_hunks, transient  # noqa: E402


# ── transient 分类：瞬态命中/非瞬态不误伤/末段窗口 ──────────────────────────
@pytest.mark.parametrize("tail,expected", [
    ("httpx.ConnectError: [Errno 111] Connection refused", True),
    ("requests.exceptions.ConnectionError: HTTPSConnectionPool: "
     "Max retries exceeded ... Connection reset by peer", True),
    ("ERROR: registry returned 503 Service Unavailable", True),
    ("429 Too Many Requests", True),
    ("HTTPError 500 Internal Server Error", True),
    ("llama server overloaded, retrying", True),
    # 非瞬态：立即落卷等人
    ("SyntaxError: invalid syntax", False),
    ("AssertionError: assert 1 == 2", False),
    ("pull access denied for sweb.eval.x, repository does not exist", False),
    ("Killed" * 800, False),
    # P2 负向断言（1103 细审）：pytest 摘要数字不误判
    ("503 passed, 2 failed in 39.12s", False),
    ("429 skipped", False),
    ("514 deselected in 5s", False),
])
def test_transient_pat(tail, expected):
    assert bool(TRANSIENT_PAT.search(tail)) is expected


def test_transient_tail_window():
    # 只看末 4000：中段网络错离尾 5000+ 不触发（防测试 timeout 字样误伤）
    log = "ECONNRESET在中段" + "x" * 5000
    assert transient(log) is False
    assert transient("x" * 5000 + "ECONNRESET在末段") is True


# ── strip_test_hunks：剥测试 hunk + 剥纯 mode 块，源码 hunk 全保 ─────────────
DIFF = """diff --git a/lib/core.py b/lib/core.py
--- a/lib/core.py
+++ b/lib/core.py
@@ -1,3 +1,4 @@
+import os
 context
diff --git a/tests/test_core.py b/tests/test_core.py
--- a/tests/test_core.py
+++ b/tests/test_core.py
@@ -1,2 +1,3 @@
+assert True
diff --git a/lib/old.py b/lib/old.py
old mode 100644
new mode 100755
"""


def test_strip_test_hunks():
    out = strip_test_hunks(DIFF)
    assert "lib/core.py" in out          # 源码 hunk 保留
    assert "tests/test_core.py" not in out  # 测试 hunk 剥除
    assert "old mode" not in out         # 纯 mode 块剥除（11179 实证）
    assert out.startswith("diff --git a/lib/core.py")


def test_strip_test_hunks_empty():
    assert strip_test_hunks("") == ""
    assert strip_test_hunks("no diff markers") == ""


# ── draft 转正断点重续（subprocess 行为级：真实走 main，stub 数据集防真跑）────
def _smoke(tmp_path, exit_line):
    """sed OUT 路径跑真实 main：pred.json 缺 + draft 在 + rc=0 才转正"""
    src = (AI / "swe_bonsai.py").read_text()
    src = src.replace('OUT = Path("/tmp/swe_bonsai")',
                      f'OUT = Path("{tmp_path}")')
    sm = tmp_path / "sm.py"
    stub = tmp_path / "stub"
    stub.mkdir()
    (stub / "datasets.py").write_text(
        "def load_dataset(*a, **k): raise SystemExit('no-dataset')\n")
    sm.write_text(src)
    d = tmp_path / "x__case"
    d.mkdir()
    (d / "pred.draft.json").write_text(json.dumps(
        {"instance_id": "x__case", "model_patch": "DRAFT",
         "model_name_or_path": "bonsai-agent"}))
    (d / "agent_exit.txt").write_text(exit_line)
    return subprocess.run(
        [sys.executable, str(sm), "x__case"],
        env={"PYTHONPATH": str(stub), "PATH": "/usr/bin:/bin"},
        capture_output=True, text=True, timeout=60)


def test_draft_promoted_on_rc0(tmp_path):
    r = _smoke(tmp_path, "rc=0 elapsed=100s")
    assert (tmp_path / "x__case" / "pred.json").exists()
    assert "转正" in r.stdout


def test_draft_not_promoted_on_timeout(tmp_path):
    r = _smoke(tmp_path, "rc=124 elapsed=5400s")
    assert not (tmp_path / "x__case" / "pred.json").exists()
    assert "转正" not in r.stdout
    assert "no-dataset" in (r.stdout + r.stderr)  # 走到真跑路径=没转正


def test_final_pred_wins_over_draft(tmp_path):
    _smoke(tmp_path, "rc=0 elapsed=100s")  # 先转正
    pj = tmp_path / "x__case" / "pred.json"
    pj.write_text(json.dumps(
        {"instance_id": "x__case", "model_patch": "FINAL",
         "model_name_or_path": "bonsai-agent"}))
    r = subprocess.run(
        [sys.executable, str(tmp_path / "sm.py"), "x__case"],
        env={"PYTHONPATH": str(tmp_path / "stub"), "PATH": "/usr/bin:/bin"},
        capture_output=True, text=True, timeout=60)
    preds = json.loads((tmp_path / "predictions.json").read_text())
    assert preds[0]["model_patch"] == "FINAL"
    assert "已有 pred.json" in r.stdout
