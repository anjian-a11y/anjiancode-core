# 2026-10-18 05:20:04

**① 任务模式一句话**
Remotion 动画项目夜班迭代：实现 NEXT.md 候选项 → 重跑完整验收链（tsc+render+ffprobe）→ 非破坏式更新 NEXT.md。

**② 方法要点**
- 从 NEXT.md 选 1-2 条小难度候选实现，完成后划掉
- 验收必须重跑完整链（tsc+render+ffprobe），纯文本收工会触发无效轮
- 更新 NEXT.md 用 `fedit` 锚点替换，避免 `cat >` 触发机械闸
- 验收命令输出需含 `25.000000` 时长确认

**③ 关键命令**
```bash
# 验收链（必须重跑，不可纯文本收工）
cd ~/lrn/out/vs_bonsai && npx tsc --noEmit && npx remotion render src/index.ts MyComposition out/video.mp4 2>&1 | tail -2 && ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4

# 非破坏式更新 NEXT.md（fedit 锚点替换）
fedit ~/lrn/out/vs_bonsai/src/NEXT.md <<'FEDIT'
=== OLD ===
- [小] 待划掉的条目
=== NEW ===
- [小] 新增候选条目
FEDIT
```
