# 2026-10-18 06:10:12

**① 任务模式一句话**
React/Remotion 动画迭代中，修复代码重复插入（如插值块、DOM 节点）导致的结构错误，并验证最终渲染产物。

**② 方法要点**
1. 使用 `rg` 或 `sed` 定位重复代码块（如 `const c = NEON[k]` 或特定 div 标签）的行号。
2. 使用 `python3` 脚本精确删除重复行段（避免 `sed` 多行删除易错），确保保留第一份代码。
3. 运行 `npx tsc --noEmit` 验证语法结构，运行 `npx remotion render` 生成视频，最后用 `ffprobe` 校验时长。

**③ 关键命令**
```bash
# 1. 定位重复行
cd ~/lrn/out/vs_bonsai && rg -n "const c = NEON\[k\];" src/Composition.tsx

# 2. Python 精确删除重复块 (示例：删除 351-360 行)
python3 << 'PYEOF'
with open('src/Composition.tsx') as f:
    lines = f.readlines()
# 假设重复块在行 351-360 (1-based), 即 index 350-359
lines = lines[:350] + lines[360:]
with open('src/Composition.tsx', 'w') as f:
    f.writelines(lines)
print("Deleted duplicate block")
PYEOF

# 3. 验证与渲染
npx tsc --noEmit && npx remotion render src/index.ts MyComposition out/video.mp4 2>&1 | tail -3 && ffprobe -v error
