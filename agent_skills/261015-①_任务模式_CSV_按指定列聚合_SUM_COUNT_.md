# 2026-10-15 00:12:02

① 任务模式：CSV 按指定列聚合（SUM/COUNT）写入 SQLite 并供 check.py 验收。
② 方法要点：先读 check.py 确认预期表结构、列名及输出格式；定位真实 CSV 路径；用 Python 聚合后写入 check.py 实际连接的路径（注意相对路径与 cwd）；执行验收。
③ 关键命令：
```bash
python3 - <<'EOF'
import csv, sqlite3
from collections import defaultdict
agg = defaultdict(lambda: [0.0, 0])
with open('/tmp/ae/sqlite-pipe/sales.csv') as f:
    for r in csv.DictReader(f):
        agg[r['region']][0] += float(r['amount'])
        agg[r['region']][1] += 1
con = sqlite3.connect('/tmp/ae/sqlite-pipe/out.db')
con.execute('DROP TABLE IF EXISTS summary')
con.execute('CREATE TABLE summary(region TEXT, total REAL, cnt INTEGER)')
con.executemany('INSERT INTO summary VALUES(?,?,?)',
    [(k, round(v[0],2), v[1]) for k,v in agg.items()])
con.commit(); con.close()
EOF
python3 /tmp/ae/_exp/sqlite-pipe/check.py out.db
```
