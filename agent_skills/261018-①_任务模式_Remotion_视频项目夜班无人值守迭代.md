# 2026-10-18 02:09:13

① 任务模式：Remotion 视频项目夜班无人值守迭代（读候选池→选2条实现→验收→更新NEXT.md）

② 方法要点：
- 从 `src/NEXT.md` 候选池选 2 条（优先[中]），用 `fedit` 修改 `src/Composition.tsx`（避免覆盖风险）
- 验收：`npx tsc --noEmit` + `ffprobe` 时长 grep 目标值，均 exit 0 即通过
- 更新 NEXT.md：划掉已完成项，补充新候选；fedit 失败时换锚点或追加而非覆盖

③ 关键命令：
```bash
cd ~/lrn/out/vs_bonsai && fedit src/Composition.tsx <<'FEDIT'
=== OLD ===
<旧代码片段>
=== NEW ===
<新代码片段>
FEDIT
cd ~/lrn/out/vs_bonsai && npx tsc --noEmit && npx remotion render src/index.ts MyComposition out/video.mp4 && ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4 | grep 25
```
