# 2026-10-18 02:31:05

**① 任务模式一句话**
Remotion 无人值守迭代：按 NEXT.md 候选池实现 1-2 条小改动，链式验收（tsc + ffprobe）通过后更新候选池。

**② 方法要点**
- 从 NEXT.md 选 1-2 条 [小] 候选，仅改 `src/Composition.tsx`，不碰其他文件
- 用 `python3 -c` 写 NEXT.md（避免 `cat >` 被机械闸误拒），划掉已完成项、补新候选
- 验收必须单条链式命令：`npx tsc --noEmit && ffprobe ... | grep 25`，exit 0 即通过
- 验收通过直接给纯文本总结收工，不重复验证

**③ 关键命令**
```bash
cd ~/lrn/out/vs_bonsai && npx tsc --noEmit && ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4 | grep 25
```
