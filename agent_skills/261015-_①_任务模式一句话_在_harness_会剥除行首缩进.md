# 2026-10-15 21:18:04

**① 任务模式一句话**
在 harness 会剥除行首缩进的环境（如 heredoc 或 `cat -A` 验证下）中，编写并执行多行 Python 脚本文件。

**② 方法要点**
- 避免使用 heredoc 或 `echo` 多行拼接，防止缩进被归一化/剥除。
- 使用 `python3 -c` 配合 `open(...).write(...)` 将脚本内容写入文件。
- 在 Python 字符串中显式使用 `\n` 和空格（如 `\n    `）编码缩进，确保写入文件时缩进保留。
- 外层 bash 参数用单引号包裹，内部 Python 字符串用双引号，避免引号冲突。
- 写入后先用 `cat -A` 验证缩进是否保留，再执行脚本。

**③ 关键命令**
```bash
python3 -c 'open("/path/to/script.py","w").write("import csv,sqlite3\ncon=sqlite3.connect(\"/path/to/db\")\n# 后续行用 \\n    保持缩进\n...")'
cat -A /path/to/script.py | head -10
python3 /path/to/script.py
```
