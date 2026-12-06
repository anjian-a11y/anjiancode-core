#!/usr/bin/env python3
"""把 GGUF 里所有 PQ2_0 张量从 AoS 重排成 SoA（每行 [codes][scales]）。

为什么：PQ2_0 块是 34 字节 = 2B scale + 32B codes，非 2 的幂，导致 warp 读 8 个块
(272 字节) 跨 3 个 128B 扇区。实测同访问模式下 AoS 537 GB/s vs SoA 915 GB/s (+70%)。

重排后每行布局（行字节数不变，仍是 nblocks*34）：
  [ b0.codes 32B | b1.codes 32B | ... | b(n-1).codes 32B | b0.d 2B | b1.d 2B | ... ]
codes 段整体 32 字节对齐，一次 warp 读取正好落在整数个扇区里。

文件大小、张量 offset、GGUF 元数据全部不变，只改数据区的字节顺序。
"""
import struct
import sys
import os
import shutil
import numpy as np

QK = 128
BLK = 34

SCALAR = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}


def read_str(f):
    n = struct.unpack('<Q', f.read(8))[0]
    return f.read(n)


def skip_val(f, t):
    if t in SCALAR:
        f.read(SCALAR[t])
    elif t == 8:
        read_str(f)
    elif t == 9:
        at = struct.unpack('<I', f.read(4))[0]
        n = struct.unpack('<Q', f.read(8))[0]
        for _ in range(n):
            skip_val(f, at)
    else:
        raise ValueError(f"未知 kv 类型 {t}")


def parse(path):
    """返回 (data_offset, [(name, ne, type, offset, nbytes)])"""
    with open(path, 'rb') as f:
        magic = f.read(4)
        if magic != b'GGUF':
            raise SystemExit(f"不是 GGUF: {magic}")
        ver = struct.unpack('<I', f.read(4))[0]
        nt = struct.unpack('<Q', f.read(8))[0]
        nkv = struct.unpack('<Q', f.read(8))[0]
        for _ in range(nkv):
            read_str(f)
            t = struct.unpack('<I', f.read(4))[0]
            skip_val(f, t)
        infos = []
        for _ in range(nt):
            name = read_str(f).decode('utf-8', 'replace')
            nd = struct.unpack('<I', f.read(4))[0]
            ne = [struct.unpack('<Q', f.read(8))[0] for _ in range(nd)]
            tp = struct.unpack('<I', f.read(4))[0]
            off = struct.unpack('<Q', f.read(8))[0]
            infos.append((name, ne, tp, off))
        info_end = f.tell()
    align = 32
    data_off = (info_end + align - 1) // align * align
    # 按 offset 排序算出每个张量的字节数
    n = len(infos)
    order = sorted(range(n), key=lambda i: infos[i][3])
    out = []
    for k, i in enumerate(order):
        name, ne, tp, off = infos[i]
        end = infos[order[k + 1]][3] if k + 1 < n else None
        cnt = 1
        for x in ne:
            cnt *= x
        if tp == 142:
            nbytes = cnt // QK * BLK
        elif tp == 2:      # Q4_0, 18/32
            nbytes = cnt // 32 * 18
        elif tp == 0:      # f32
            nbytes = cnt * 4
        elif tp == 1:      # f16
            nbytes = cnt * 2
        elif tp == 30:     # bf16
            nbytes = cnt * 2
        else:
            nbytes = end - off if end is not None else None
        out.append((name, ne, tp, off, nbytes))
    return data_off, out


def repack_one(f, data_off, off, nbytes, nrows, nblocks):
    f.seek(data_off + off)
    raw = f.read(nbytes)
    if len(raw) != nbytes:
        raise SystemExit(f"读短了: 期望 {nbytes} 实得 {len(raw)}")
    arr = np.frombuffer(raw, dtype=np.uint8)
    if arr.size != nrows * nblocks * BLK:
        raise SystemExit(f"尺寸不符 {arr.size} != {nrows*nblocks*BLK}")
    a = arr.reshape(nrows, nblocks, BLK)
    # 每行: [所有块的 codes 连续][所有块的 scales 连续]，行内交替（不是全局分段）
    codes = np.ascontiguousarray(a[:, :, 2:BLK]).reshape(nrows, nblocks * 32)
    scales = np.ascontiguousarray(a[:, :, 0:2])                       # (nrows, nblocks, 2)
    scales = scales.reshape(nrows, nblocks * 2)
    out = np.concatenate([codes, scales], axis=1)                     # (nrows, nblocks*34)
    f.seek(data_off + off)
    f.write(out.tobytes())


def main():
    src = sys.argv[1]
    dst = sys.argv[2]
    if os.path.exists(dst) and os.path.getsize(dst) == os.path.getsize(src):
        print("目标已存在且大小一致，直接复用")
    else:
        print(f"复制 {src} -> {dst}")
        shutil.copyfile(src, dst)

    data_off, infos = parse(dst)
    pq = [x for x in infos if x[2] == 142]
    total = sum(x[4] or 0 for x in pq)
    print(f"data_offset={data_off}  张量 {len(infos)} 个，其中 PQ2_0 {len(pq)} 个，共 {total/1048576:.0f} MB")

    done = 0
    with open(dst, 'r+b') as f:
        for name, ne, tp, off, nbytes in pq:
            nblocks = ne[0] // QK
            nrows = 1
            for x in ne[1:]:
                nrows *= x
            repack_one(f, data_off, off, nbytes, nrows, nblocks)
            done += nbytes
            if done // (256 << 20) != (done - nbytes) // (256 << 20):
                print(f"  {done/1048576:.0f} MB ...", flush=True)
    print("完成")


if __name__ == '__main__':
    main()


def verify(src, dst, ntensors=3):
    """逐元素校验：解出 (code, scale) 后必须完全一致。"""
    data_off, infos = parse(src)
    pq = [x for x in infos if x[2] == 142]
    ok = True
    for name, ne, tp, off, nbytes in pq[:ntensors]:
        nblocks = ne[0] // QK
        nrows = 1
        for x in ne[1:]:
            nrows *= x
        with open(src, 'rb') as f:
            f.seek(data_off + off)
            a = np.frombuffer(f.read(nbytes), dtype=np.uint8).reshape(nrows, nblocks, BLK)
        with open(dst, 'rb') as f:
            f.seek(data_off + off)
            b = np.frombuffer(f.read(nbytes), dtype=np.uint8).reshape(nrows, nblocks * 32 + nblocks * 2)
        bcodes = b[:, :nblocks * 32].reshape(nrows, nblocks, 32)
        bscales = b[:, nblocks * 32:].reshape(nrows, nblocks, 2)
        same = np.array_equal(a[:, :, 2:], bcodes) and np.array_equal(a[:, :, :2], bscales)
        print(f"  {name}: {same}")
        ok = ok and same
    return ok
