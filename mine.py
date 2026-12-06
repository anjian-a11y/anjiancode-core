#!/usr/bin/env python3
"""code miner: 库切块 → Bonsai 锚定评分 → 高分片段 JSONL 落盘 → 断点重续
用法: mine.py <lib_dir> [--files a.c,b.c] [--out out.jsonl] [--workers 5] [--thresh 4]
"""
import argparse, json, os, re, sys, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

PORT = "18087"
CHUNK = 150  # 行窗口

ANCHORS = """## 校准锚样例（已知高效代码的真实例子）

锚1 zlib/crc32.c —— CRC 查表+位运算（bit_tricks:5, ds:4, why: 8bit 表驱动把逐位模除变成一次查表，SIMD 不可用时这是极致）
  u32 crc32(u32 crc, const u8 *buf, size_t len) {
      crc = crc ^ 0xffffffff;
      while (len--) crc = crc_table[(crc ^ *buf++) & 0xff] ^ (crc >> 8);
      return crc ^ 0xffffffff; }

锚2 redis/listpack.c —— 变长整数编码（mem:5, complexity:4, why: 14bit/32bit...按值域自适应编码，小整数 1 字节，省内存且读路径零分支预测惩罚）
  if (v <= 63) { ... 1字节 } else if (v <= 16383) { ... 2字节 } else { ... 5字节 }

锚3 sqlite/btree.c —— B-tree 页内二分（complexity:5, cache:5, why: 节点内 binary search 让单页 4KB 内查找 O(log n)，页即缓存行友好单元）

锚4 python/numpy —— 向量化代替逐元素循环（complexity:5, mem:4, why: einsum/dot 把三重循环压成一句 BLAS 调用，连续内存+SIMD，比裸 python 循环快两个数量级）
  logits = x @ W  # BLAS，而非 for i in range(n): for j ...

评分维度（每条 0-5）：bit_tricks 位技巧/查表 | cache 缓存友好/局部性 | mem 内存布局/池/零拷贝 | complexity 复杂度优于常规 | ds 数据结构巧用 | micro SIMD/对齐/分支预测
verdict 总分定义：5=教科书级可进技能库 4=高价值 3=有价值 2=常规工程 0-1=模板代码"""

SYSTEM = """你是高效代码评审员。对给定代码块按维度评分，只输出一个 JSON 对象，无其他文字：
{"verdict": 0-5整数, "bit_tricks": 0-5, "cache": 0-5, "mem": 0-5, "complexity": 0-5, "ds": 0-5, "micro": 0-5, "why": "一句话中文", "spot": "块内最亮点的函数名或行号"}
严格按锚样例校准：常规 for 循环/普通封装/模板代码一律 0-2。宁缺毋滥。

""" + ANCHORS

def list_files(lib_dir, only=None):
    # 目录级：vendored 驱动/固件/三方库全是寄存器定义，bonsai 评 0-2 纯烧算力
    skip = re.compile(r"(test|doc|example|bench|fuzz|vendor|third_party|thirdparty|firmware|_driver|hiprtc|amdpci|nv_pma|cupti)", re.I)
    # 文件级：枚举/寄存器/packet 定义头（soc21_enum.h / a6xx.xml.h / kfd_ioctl.h 同类）
    skipfile = re.compile(r"(_enum|_pkt|\.xml\.|_ioctl|_registers)")
    out = []
    for root, dirs, names in os.walk(lib_dir):
        dirs[:] = [d for d in dirs if d not in (".git",) ]
        for n in names:
            if not n.endswith((".c", ".h", ".cc", ".cpp", ".py")):
                continue
            if skip.search(n) or skip.search(root) or skipfile.search(n):
                continue
            if only and n not in only:
                continue
            out.append(os.path.join(root, n))
    return sorted(out)

TABLE_RE = re.compile(r"0x[0-9a-fA-F]+[uUlL]*|\d{4,}|[,;{}()\[\]\s]")

def is_table(s):  # 数字表块: 剥掉 hex/长数字/分隔符后残余 <15%（8900 字符 CRC 表 = 7800 token, 4 并发爆 32K 统一 KV 池）
    return len(TABLE_RE.sub("", s)) < 0.15 * len(s)

def chunk_file(path):
    with open(path, errors="replace") as f:
        lines = [(n, l) for n, l in enumerate(f, 1) if len(l) <= 300]  # 丢超长表数据行，保原始行号
    return [(lines[i][0], "".join(l for _, l in lines[i:i + CHUNK]))
            for i in range(0, len(lines), CHUNK)
            if len("".join(l for _, l in lines[i:i + CHUNK])) <= 9000
            and not is_table("".join(l for _, l in lines[i:i + CHUNK]))]  # 丢数字表块（token 密度谓词）

def ask_bonsai(code, retries=1):
    body = {"model": "x", "messages": [{"role": "system", "content": SYSTEM},
        {"role": "user", "content": code}], "max_tokens": 300,
        "temperature": 0, "chat_template_kwargs": {"enable_thinking": False}}
    for _ in range(retries + 1):
        req = urllib.request.Request(
            "http://127.0.0.1:%s/v1/chat/completions" % PORT,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                txt = json.load(r)["choices"][0]["message"].get("content", "")
            m = re.search(r"\{.*\}", txt, re.S)
            if not m:
                raise ValueError("no json in: " + txt[:80])
            d = json.loads(m.group(0))
            d["verdict"] = int(d["verdict"])
            return d
        except Exception as e:
            err = str(e)
    raise RuntimeError(err)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("lib_dir")
    ap.add_argument("--files", help="逗号分隔文件名白名单")
    ap.add_argument("--out", default=None)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--thresh", type=int, default=4)
    a = ap.parse_args()
    lib = os.path.basename(os.path.abspath(a.lib_dir))
    out_path = a.out or os.path.expanduser("~/lrn/ai/mine_out/%s.jsonl" % lib)
    prog_path = out_path + ".prog"
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    done = set()
    if os.path.exists(prog_path):
        done = set(json.load(open(prog_path)))
    only = set(a.files.split(",")) if a.files else None
    files = list_files(a.lib_dir, only)
    jobs = []
    for fp in files:
        rel = os.path.relpath(fp, a.lib_dir)
        for lo, code in chunk_file(fp):
            cid = "%s:%d" % (rel, lo + 1)
            if cid not in done:
                jobs.append((cid, rel, lo, code))
    print("[%s] files=%d chunks=%d todo=%d thresh>=%d" % (lib, len(files), len(jobs) + len(done), len(jobs), a.thresh))
    lock = threading.Lock()
    hits = fails = 0
    t0 = time.time()

    def work(job):
        cid, rel, lo, code = job
        d = ask_bonsai(code)
        return cid, rel, lo, code, d

    with ThreadPoolExecutor(a.workers) as ex, open(out_path, "a") as fo:
        futs = {ex.submit(work, j): j for j in jobs}
        for n, fu in enumerate(as_completed(futs), 1):
            j = futs[fu]
            try:
                cid, rel, lo, code, d = fu.result()
            except Exception as e:
                with lock:
                    fails += 1
                print("FAIL %s: %s" % (j[0], str(e)[:60]))
                continue
            with lock:
                done.add(cid)
                if d["verdict"] >= a.thresh:
                    fo.write(json.dumps({"lib": lib, "file": rel, "line": lo + 1,
                        "verdict": d["verdict"], "dims": {k: d.get(k) for k in
                        ("bit_tricks", "cache", "mem", "complexity", "ds", "micro")},
                        "why": d.get("why", ""), "spot": d.get("spot", ""), "code": code},
                        ensure_ascii=False) + "\n")
                    fo.flush()
                    hits += 1
            if n % 20 == 0 or n == len(jobs):
                json.dump(list(done), open(prog_path, "w"))
                el = time.time() - t0
                print("[%d/%d] hits=%d fails=%d %.0fs" % (n, len(jobs), hits, fails, el))
    json.dump(list(done), open(prog_path, "w"))
    print("DONE lib=%s hits=%d fails=%d wall=%.0fs out=%s" % (lib, hits, fails, time.time() - t0, out_path))

if __name__ == "__main__":
    main()
