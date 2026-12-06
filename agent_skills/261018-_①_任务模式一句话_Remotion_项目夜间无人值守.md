# 2026-10-18 02:45:43

**① 任务模式一句话**
Remotion 项目夜间无人值守迭代：从候选池选取低复杂度视觉增强项，通过 `fedit` 精确替换代码，链式执行 `tsc` + `remotion render` + `ffprobe` 验收，并更新候选池状态。

**② 方法要点**
- 从 `src/NEXT.md` 选取 `[小]` 标签的候选项，避免覆盖已有文件（机械闸会拒 `>` 重定向，改用 `fedit`）。
- 使用 `fedit` 的 `OLD`/`NEW` 块精确替换代码，确保字节级匹配（注意行号/内容漂移，如 `248` vs `238`）。
- 验收链式命令必须 `exit 0`：`tsc --noEmit`（0 错）→ `remotion render`（750/750 帧）→ `ffprobe`（duration 匹配预期，如 `25.000000`）。
- 完成后更新 `NEXT.md`：划掉已完成项，补充新候选，保持候选池非空。

**③ 关键命令**
```bash
# 1. 代码修改（fedit 替换）
cd ~/lrn/out/vs_bonsai && fedit src/Composition.tsx <<'FEDIT'
=== OLD ===
    const fall = spring({ frame: age, fps: 30, config: { damping: 8, stiffness: 140 } });
=== NEW ===
    const fall = spring({ frame: age, fps: 30, config: { damping: 8, stiffness: 140 } });
    const bob = fall > 0.95 ? Math.sin(x *
