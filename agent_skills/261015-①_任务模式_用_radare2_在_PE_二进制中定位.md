# 2026-10-15 23:54:16

① 任务模式：用 radare2 在 PE 二进制中定位字符串并查交叉引用。
② 方法要点：r2 的 `-c` 参数中 `x` 命令对字符串搜索语法易错（常被误解析为文件路径），且 `-d` 调试模式对 DLL 可能不兼容；改用 `strings` 命令导出字符串列表，再用 `grep -n` 获取行号/偏移，结合 `objdump`/`strings` 的绝对偏移定位，最后用 `xref` 或 `info` 查交叉引用。
③ 关键命令：
```bash
r2 -d /path/to/battle.net.dll -c 'strings' > /tmp/strings.txt 2>/dev/null
grep -n "localbattle.net" /tmp/strings.txt
# 获取偏移后查交叉引用（需先分析）
r2 /path/to/battle.net.dll -c 'afl; xref @0xOFFSET' > /tmp/xref.txt 2>&1
```
