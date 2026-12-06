# 2026-10-21 20:58:49

## 任务
在 /tmp/staged_par 下创建两个互不引用的单文件 Python 脚本 a.py（打印 hello-par）与 b.py（打印 world-par），工作目录 /tmp/staged_par。

## 产物
- /tmp/staged_par/a.py — 单行 `print("hello-par")`
- /tmp/staged_par/b.py — 单行 `print("world-par")`
验证方式：`cd /tmp/staged_par && python3 a.py | grep -q hello-par && python3 b.py | grep -q world-par`（exit=0 即 PASS）

## 关键命令
```bash
cd /tmp/staged_par
printf 'print("hello-par")\n' > a.py
printf 'print("world-par")\n' > b.py
python3 a.py | grep -q hello-par && python3 b.py | grep -q world-par && echo PASS
```

## 坑
- 新鲜度闸：若验收前产物 mtime 被判定为旧（发车前），即使内容正确也会判未过；须用 `printf > file` 重写刷新 mtime 后再跑验收。
- 文件内容必须严格单行 print，无 import/函数/注释，否则违反"互不引用、一文件一块"规格。
