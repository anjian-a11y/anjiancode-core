#!/usr/bin/env python3
"""loggrep.py — 战报日志全文检索（单文件，stdlib 优先）。

数据源: ~/Desktop/logs/*.log
db:     ~/Desktop/logs/.loggrep.db
schema: files(path, mtime) + FTS5 表 log_fts(path, lineno, content, tokenize='trigram')

子命令:
  build        增量索引：只索引 mtime 变化的文件，重索引前删该文件旧行
  search Q     输出 文件名:行号:命中行原文，行数上限 40，附命中文件数统计
               支持 -C N（匹配行前后各 N 行上下文，去重有序）与 --since HH:MM（时间窗过滤）
  list         列已索引文件数 + 最新索引时间
"""
import os
import re
import sqlite3
import sys
import time

BASE = os.path.expanduser("~/Desktop/logs")
DB = os.path.join(BASE, ".loggrep.db")
MAX_LINES = 40
MIN_TRIGRAM = 3


def open_db():
    con = sqlite3.connect(DB)
    con.execute("CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, mtime REAL)")
    con.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS log_fts "
        "USING fts5(path, lineno, content, tokenize='trigram')"
    )
    return con


def line_time(content):
    """从行首 [HH:MM:SS] 解析出 (HH, MM) 元组，解析不了返回 None。"""
    m = re.match(r"^\[(\d{1,2}):(\d{1,2}):(\d{1,2})\]", content)
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)))


def parse_since(since_str):
    """校验并解析 'HH:MM'，返回 (HH, MM) 元组，非法抛 ValueError。"""
    m = re.match(r"^(\d{1,2}):(\d{1,2})$", since_str)
    if not m:
        raise ValueError(f"invalid --since {since_str!r}, expect HH:MM")
    hh, mm = int(m.group(1)), int(m.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise ValueError(f"--since {since_str!r} out of range")
    return (hh, mm)


def in_window(content, since):
    """行时间 >= since 返回 True（闭区间下界），否则 False。"""
    t = line_time(content)
    if t is None:
        return False
    return t >= since


def read_lines(path):
    """读文件全部行（保留换行），供上下文展开。"""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.readlines()


def expand_lines(linenos, context, total):
    """对一组行号按 context 展开，返回有序去重的行号列表（1-based）。"""
    if context <= 0:
        return sorted(set(linenos))
    needed = set()
    for ln in linenos:
        for off in range(ln - context, ln + context + 1):
            if 1 <= off <= total:
                needed.add(off)
    return sorted(needed)


def build():
    con = open_db()
    changed = 0
    for name in sorted(os.listdir(BASE)):
        if not name.endswith(".log"):
            continue
        p = os.path.join(BASE, name)
        if not os.path.isfile(p):
            continue
        mtime = os.path.getmtime(p)
        row = con.execute("SELECT mtime FROM files WHERE path=?", (p,)).fetchone()
        if row is None or row[0] != mtime:
            changed += 1
            con.execute("DELETE FROM log_fts WHERE path=?", (p,))
            con.execute("DELETE FROM files WHERE path=?", (p,))
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                for lineno, line in enumerate(f, 1):
                    con.execute(
                        "INSERT INTO log_fts(path, lineno, content) VALUES(?,?,?)",
                        (p, lineno, line.rstrip("\n")),
                    )
            con.execute("INSERT INTO files(path, mtime) VALUES(?,?)", (p, mtime))
    con.commit()
    con.execute("PRAGMA optimize")
    cnt = con.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    latest = con.execute("SELECT MAX(mtime) FROM files").fetchone()[0]
    con.close()
    print(f"build: 变化文件 {changed} 个，已索引 {cnt} 个文件")
    if latest is None:
        print(f"build: 最新索引时间 None")
    else:
        print(f"build: 最新索引时间 {time.ctime(latest)}")


def search(query, context=0, since=None):
    con = open_db()
    if len(query) < MIN_TRIGRAM:
        rows = con.execute(
            "SELECT path, lineno, content FROM log_fts WHERE content LIKE ? "
            "ORDER BY path, lineno LIMIT ?",
            ("%" + query + "%", MAX_LINES),
        ).fetchall()
        mode = "LIKE"
    else:
        rows = con.execute(
            "SELECT path, lineno, content FROM log_fts WHERE content MATCH ? "
            "ORDER BY path, lineno LIMIT ?",
            (query, MAX_LINES),
        ).fetchall()
        mode = "MATCH"
    con.close()

    if since is not None:
        rows = [r for r in rows if in_window(r[2], since)]

    by_path = {}
    for path, lineno, content in rows:
        by_path.setdefault(path, []).append(lineno)

    out = []
    for path in sorted(by_path):
        try:
            lines = read_lines(path)
        except OSError:
            lines = []
        total = len(lines)
        for ln in expand_lines(by_path[path], context, total):
            idx = ln - 1
            content = lines[idx].rstrip("\n") if 0 <= idx < len(lines) else ""
            out.append((path, ln, content))

    for path, lineno, content in out:
        print(f"{os.path.basename(path)}:{lineno}:{content}")
    nfiles = len({p for p, _, _ in out})
    print(f"[统计] 命中文件数 {nfiles}（模式 {mode}，显示 {len(out)} 行）")


def parse_search_args(args):
    """解析 search 参数：返回 (query, context, since)。支持 -C N 与 --since HH:MM。"""
    context = 0
    since = None
    query_parts = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "-C":
            if i + 1 >= len(args):
                raise ValueError("-C requires a number")
            context = int(args[i + 1])
            i += 2
        elif a == "--since":
            if i + 1 >= len(args):
                raise ValueError("--since requires HH:MM")
            since = parse_since(args[i + 1])
            i += 2
        else:
            query_parts.append(a)
            i += 1
    query = " ".join(query_parts)
    if not query:
        raise ValueError("query is empty")
    return query, context, since


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    cmd = sys.argv[1]
    if cmd == "build":
        build()
    elif cmd == "search":
        if len(sys.argv) < 3:
            print("usage: loggrep.py search [QUERY ...] [-C N] [--since HH:MM]")
            sys.exit(1)
        try:
            query, context, since = parse_search_args(sys.argv[2:])
        except ValueError as e:
            print(f"error: {e}")
            sys.exit(1)
        search(query, context=context, since=since)
    elif cmd == "list":
        con = open_db()
        cnt = con.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        latest = con.execute("SELECT MAX(mtime) FROM files").fetchone()[0]
        con.close()
        if latest is None:
            print(f"list: 已索引 {cnt} 个文件，最新索引时间 None")
        else:
            print(f"list: 已索引 {cnt} 个文件，最新索引时间 {time.ctime(latest)}")
    else:
        print("usage: loggrep.py {build|search QUERY|list}")
        sys.exit(1)


if __name__ == "__main__":
    main()
