# 2026-10-18 21:23:49

① 任务模式：带 cookie 批量爬取 Pixiv 用户作品简介，按标签筛选特定系列（如星铁）并输出 Markdown 文件。
② 方法要点：
- 使用 `profile/all` 接口获取全量作品列表（未登录仅返回全年龄件，需带 `PHPSESSID` 获取 R 级）。
- 脚本采用 Python 块缓冲，输出文件仅在脚本结束后才落盘，需等待进程结束（约 119 件 × 3s ≈ 6 分钟）后再检查。
- 验收时通过 `grep -c` 对账：星铁作品数 + 非星铁跳过数 = 总作品数。
③ 关键命令：
```bash
# 启动爬取（带 cookie）
python3 ~/lrn/ai/pxv_desc.py <UID> --hsr --ck <PHPSESSID> --out ~/lrn/out/<name>.md

# 监控进程与最终落盘
sleep 360; ps -p <PID> -o pid,etime; ls -la ~/lrn/out/<name>.md

# 验收对账
grep -c "## " ~/lrn/out/<name>.md; grep -c "非星铁，跳过" ~/lrn/out/<name>.log
```
