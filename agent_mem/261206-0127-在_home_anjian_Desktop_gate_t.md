# 2026-12-06 01:27:45

## 已办
已在 ~/Desktop/gate_true 编写并落盘 wordcount.py（argparse 收文件位置参数，`re.findall(r'[A-Za-z]+', text.lower())` 提词 + `Counter` 计频，`sorted(key=(-count, word))` 输出前 20 名），并用含同频词的样例自验通过（apple 4 → banana 3 → 18 个 1 次词严格字母序，恰好 20 行），验收闸 exit=0 通过。

## 产物
- `~/Desktop/gate_true/wordcount.py`（703 字节）— 验证方式：`python3 wordcount.py <样例>` 比对预期输出；验收闸命令 exit=0

## 关键命令
```bash
cd ~/Desktop/gate_true

# 造含同频词的样例（验证 tie-break 字母序）
printf 'apple apple apple apple banana banana banana cherry dog elephant fox goat horse ice jam king lion moon nest owl pig quail rat sun tie\n' > /tmp/wc_sample.txt

# 跑脚本：期望 apple 4 / banana 3 / 其余 1 次词按字母序，共 20 行
python3 wordcount.py /tmp/wc_sample.txt | tee /tmp/wc_out.txt
wc -l < /tmp/wc_out.txt   # 期望 20

# 排序逻辑单点复核（不依赖脚本）
sort /tmp/wc_out.txt | head -3
```

## 坑
- **`__pycache__` 污染**：自验时用 `import wordcount` 而非子进程调用，会在任务目录生成 `__pycache__/`，被验收闸计入"本任务改动文件"。修法：自验一律用 `python3 wordcount.py <file>` 子进程方式；若已生成，`rm -rf __pycache__` 后再交验收。
- **tie-break 必须显式**：只写 `sorted(items, key=lambda kv: -kv[1])` 时同频词顺序取决于 Counter 插入序（即文本出现序），不稳定。修法：
