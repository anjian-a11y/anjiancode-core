#!/usr/bin/env python3
# Patch legacy Prism Q2_0 (type 42, group128) -> PQ2_0 (type 142) in GGUF.
# Fork GGUF variant: ne dims are int64 (8 bytes each).
import struct, sys, os

SRC = os.path.expanduser("~/bigdata/gguf_dl/Ternary-Bonsai-27B-dspark-Q4_1.gguf")
DST = "/tmp/dspark_patched.gguf"

# type traits: {id: (blck_size, type_size)}
TS = {
    0:  (1, 4),    # F32
    1:  (1, 2),    # F16
    2:  (32, 18),  # Q4_0
    3:  (32, 20),  # Q4_1
    6:  (32, 18),  # Q5_0
    7:  (32, 22),  # Q5_1
    8:  (32, 34),  # Q8_0
    30: (1, 2),    # BF16
    42: (64, 18),  # official Q2_0 (group 64)
    142: (128, 34),# PQ2_0 (group 128)
}

data = bytearray(open(SRC, "rb").read())
assert data[:4] == b"GGUF"
ver, n_tensors, n_kv = struct.unpack_from("<IQQ", data, 4)
print(f"version {ver} n_tensors {n_tensors} n_kv {n_kv}")

SZ = {0:1, 1:1, 2:2, 3:2, 4:4, 5:4, 6:4, 7:1, 10:8, 11:8, 12:8}

def rd_str(off):
    (n,) = struct.unpack_from("<Q", data, off)
    return data[off+8:off+8+n].decode('utf8', 'replace'), off+8+n

off = 4+4+8+8
for _ in range(n_kv):
    key, off = rd_str(off)
    (t,) = struct.unpack_from("<I", data, off); off += 4
    if t == 8:
        _, off = rd_str(off)
    elif t == 9:
        (et,) = struct.unpack_from("<I", data, off); off += 4
        (n,) = struct.unpack_from("<Q", data, off); off += 8
        if et == 8:
            for _ in range(n):
                _, off = rd_str(off)
        else:
            off += n * SZ[et]
    else:
        off += SZ[t]
print(f"tensor section starts at {off}")

entries = []
p = off
for i in range(n_tensors):
    name, p = rd_str(p)
    (nd,) = struct.unpack_from("<I", data, p); p += 4
    ne = list(struct.unpack_from(f"<{nd}q", data, p)); p += 8*nd
    (ty,) = struct.unpack_from("<i", data, p)
    ty_off = p; p += 4
    (fo,) = struct.unpack_from("<Q", data, p); p += 8
    entries.append((name, tuple(ne), ty, ty_off, fo))

print(f"parsed {len(entries)} entries, walk end {p}")

def row_size(ty, ne):
    bl, tsz = TS[ty]
    assert ne[0] % bl == 0, (name, ne, ty)
    return (ne[0] // bl) * tsz

# offset self-check with types AS PATCHED (42 -> 142)
ALIGN = 32
patched = []
cur = 0
ok = True
for (name, ne, ty, ty_off, fo) in entries:
    ety = 142 if ty == 42 else ty
    if ty == 42: patched.append((name, ty_off))
    if cur != fo:
        print(f"MISMATCH {name}: file offset {fo} expected {cur}")
        ok = False
    cur = fo + row_size(ety, ne) * (ne[1] if len(ne) > 1 else 1) * (ne[2] if len(ne) > 2 else 1) * (ne[3] if len(ne) > 3 else 1)
    cur = (cur + ALIGN - 1) & ~(ALIGN - 1)
print(f"offset check {'PASS' if ok else 'FAIL'}, type-42 tensors: {len(patched)}")

if ok and patched:
    for name, ty_off in patched:
        struct.pack_into("<i", data, ty_off, 142)
        print(f"patched {name} @ {ty_off}: 42 -> 142")
    open(DST+".tmp", "wb").write(data)
    os.replace(DST+".tmp", DST)
    print(f"WROTE {DST} ({len(data)} bytes)")
else:
    for e in entries:
        print(e)
