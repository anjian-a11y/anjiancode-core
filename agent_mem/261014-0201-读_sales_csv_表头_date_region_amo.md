# 2026-10-14 02:01:05

任务：读 sales.csv，用 python3 sqlite3 建 out.db 的 summary 表，按 region 聚合 amount 总和（2位小数）与行数。
最终结果：成功建库并写入 4 行数据（east 5540.0/13, north 3686.0/7, south 6576.0/13, west 3432.0/7），验收通过。
关键决策/坑：用 csv.DictReader 逐行聚合（defaultdict）而非 SQL 聚合，确保 total 保留 2 位小数；注意 wc -l 显示 40 行含表头，实际数据行 40 行（文件末尾无换行符导致 wc 少计一行），最终以 Python 实际读取的 40 行为准。
