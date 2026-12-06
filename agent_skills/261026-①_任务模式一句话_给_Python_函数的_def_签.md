# 2026-10-26 02:13:12

① 任务模式一句话：给 Python 函数的 `def` 签名追加带默认值的参数，并在函数体返回前按该参数条件注入新键值对。

② 方法要点：
- 用 `python3 - <<'PY'` 内联脚本做精确字符串替换（`old`/`new` 含真实换行），避免 sed 特殊字符翻车。
- 替换后 `grep -n` 确认签名行、注入行、条件行三处都命中，并用 `python3 -m py_compile` 验证语法。
- 只改目标函数，不动其余逻辑；替换字符串必须与文件实际内容（含缩进）完全一致。

③ 关键命令：
```bash
python3 - <<'PY'
p="/path/to/file.py"
src=open(p,encoding="utf-8").read()
old1='def compile_one(fp):\n    """'
new1='def compile_one(fp, raw=False):\n    """'
src=src.replace(old1,new1,1)
old2='    return slug, card'
new2='    if raw:\n        card["raw"] = t\n    return slug, card'
src=src.replace(old2,new2,1)
open(p,"w",encoding="utf-8").write(src)
print("done")
PY
grep -n 'def compile_one' file.py && grep -n 'card\["raw"\] = t' file.py && python3 -m py_compile file.py && echo COMPILE_OK
```
