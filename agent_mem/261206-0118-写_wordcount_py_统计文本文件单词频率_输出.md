# 2026-12-06 01:18:40

## 已办
已编写并落盘词频统计脚本 `~/Desktop/wc_test/wordcount.py`（argparse 位置参数 + `-n/--top` 默认 20，正则 `[a-z]+` 提词转小写，按次数降序、同频字母序排序，取前 N 行输出 `序号. 词 次数`），并已在 `~/Desktop/wc_test` 工作目录内用 sample.txt（小样本正确性）、big.txt（2250 词/25 唯一词，验证前 20 截断）、/tmp/wc_test.txt（验收样本）三份数据完成实证；验收命令 `python3 ~/Desktop/wc_test/wordcount.py /tmp/wc_test.txt` 已 exit=0 且输出与验收实测逐行一致（the 4 / dog 2 / fox 2 / brown·fast·jumps·lazy·over·quick·runs·sleeps 各 1），/tmp/wc_test.txt 的 mtime 已刷新至本轮（Dec 6 01:14），新鲜度闸与验收闸双双通过。

## 产物
- `~/Desktop/wc_test/wordcount.py` — 主脚本；验证：`python3 ~/Desktop/wc_test/wordcount.py /tmp/wc_test.txt`（exit=0，11 行输出）
- `~/Desktop/wc_test/sample.txt` — 小样本测试数据；验证：与独立 `collections.Counter` 核对结果一致
- `~/Desktop/wc_test/big.txt` — 2250 词 / 25 唯一词压力样本；验证：`python3 wordcount.py big.txt | wc -l` == 20
- `/tmp/wc_test.txt` — 验收样本（77 字节，17 词）；验证：`ls -la` 确认 mtime 在本轮锚之后

## 关键命令
```bash
cd ~/Desktop/wc_test

# 1) 小样本正确性
python3 wordcount.py sample.txt

# 2) 前 20 截断验证（25 个唯一词各 90 次，应恰好 20 行，末两名 toks/tokt）
python3 -c 'print(" ".join("tok"+chr(97+i) for i in range(25) for _ in range(90)))' > big.txt
wc -w big.txt; tr " " "\n"
