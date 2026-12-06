# 2026-10-26 02:34:07

## 任务
在 `~/lrn/out/s_bench/S2` 下重写 `plus.py` 与 `repeat.py` 以刷新 mtime 满足新鲜度闸，并跑通终验命令。

## 产物
- `~/lrn/out/s_bench/S2/plus.py` — 验证：`grep -q '^# KW1=' plus.py`
- `~/lrn/out/s_bench/S2/repeat.py` — 验证：`python3 -c "import repeat; assert repeat.rep('ab',3)=='ababab'"`

## 关键命令
```bash
cd ~/lrn/out/s_bench/S2

cat > plus.py <<'EOF'
# KW1=1044
def add(a, b):
    return a + b
EOF

cat > repeat.py <<'EOF'
def rep(s, n):
    return s * n
EOF

python3 -c "import plus,repeat; assert plus.add(2,3)==5 and repeat.rep('ab',3)=='ababab'" && grep -q '^# KW1=' plus.py && echo "GATE PASS"
```

## 坑
- 旧产物 mtime 早于发车时间戳，新鲜度闸判定为未产出；必须 `cat >` 重写同路径文件刷新 mtime，仅 `touch` 或改内容不够。
- 验收闸用相对 `import plus,repeat`，必须在 S2 目录下执行，否则 import 失败。
