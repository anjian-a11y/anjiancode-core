# 2026-12-06 01:26:21

**①任务模式**：把 CSV/TSV 转成 JSONL（或任何"表格文本→结构化行"）的一次性脚本，用标准库解析而非手写 split。

**②方法要点**
- 解析一律交给 `csv.DictReader`（自动处理引号内逗号/换行/`""` 转义），自己 `line.split(',')` 必错。
- 分隔符走 argparse `--delimiter`，默认 `,`；shell 传 tab 用 `--delimiter "$(printf '\t')"`，`$'\t'` 在某些调用链会被吞。
- 已知坑：行内列数多于表头时 DictReader 会塞进 `None` 键（restkey），JSON 序列化前需过滤或改名。
- 自验必须造"脏"样本：引号内逗号、引号内换行、空字段、列数不齐，逐行 `json.loads` 回读断言。

**③关键命令**
```bash
# 核心实现（csv.DictReader + json.dumps）
python3 - <<'EOF'
import argparse, csv, json
p = argparse.ArgumentParser(description="Convert CSV to JSONL")
p.add_argument("input"); p.add_argument("-o","--output")
p.add_argument("--delimiter", default=",")
a = p.parse_args()
assert len(a.delimiter) == 1, "delimiter must be a single character"
with open(a.input, newline='', encoding='utf-8') as f:
    for row in csv.DictReader(f, delimiter=a.delimiter):
        row.pop(None, None)          # 丢弃多余列(restkey)
        print(json.dumps(row, ensure_ascii=False))
EOF

# 自验：脏样本（引号内逗号/换行/空字段）+ TSV
printf 'name,note,age\nAlice,"she said ""hi"", ok",30\nBob,"line1\nline2",25\n' > t.csv
python3 convert.py t.csv | python3 -c "import sys,json;[print(json.loads(l)) for l in sys.stdin]"
printf 'id\tnote\n1\t"tab\there"\n2\t\n' > t.tsv
python3 convert.py t.tsv --delimiter "$(printf '\t')"
```
