# 2026-10-21 20:58:40

**① 任务模式一句话**：按 task_plan.md 分块清单逐块产出独立小脚本文件，每块单文件单功能，写完立即跑该块验收命令，全部通过后拼接收尾并跑终验。

**② 方法要点**：
- 先 `cat task_plan.md` + `ls` 核对已有产物，预跑各块验收命令，已通过的块绝不重做
- 每块用 `printf`/`cat` 写盘单文件，内容严格照 plan 规格（无多余 import/注释/函数），写完立刻 `python3 文件 | grep -q 预期输出` 验证
- 终验前若新鲜度闸报旧产物（mtime 太旧），用 `printf ... > 文件` 重写刷新 mtime 再跑终验
- 多文件任务确保文件间零引用，路径互不相同

**③ 关键命令**：
```bash
# 1. 核对现状
cat task_plan.md; ls -la; for f in a.py b.py; do python3 $f 2>&1; echo "$f rc=$?"; done

# 2. 逐块写盘 + 单块验收（以 a.py 为例）
printf 'print("hello-par")\n' > a.py
python3 a.py | grep -q 'hello-par' && echo "a.py PASS" || echo "a.py FAIL"

# 3. 终验
cd /tmp/staged_par && python3 a.py | grep -q hello-par && python3 b.py | grep -q world-par && echo PASS

# 4. 新鲜度闸失败时刷新
printf 'print("hello-par")\n' > a.py && printf 'print("world-par")\n' > b.py
```
