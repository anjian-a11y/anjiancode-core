# 2026-10-18 04:20:37

① 任务模式：React/TypeScript 前端动画迭代（夜班模式）——在已有视频合成项目中按 NEXT.md 候选池实现 1-2 条小改动，更新 NEXT.md，最终通过 tsc 编译 + ffprobe 时长校验验收。

② 方法要点：
- 从 NEXT.md 选取 1-2 条 [小] 难度任务，在对应组件（如 Composition.tsx）中用帧号 f 驱动 CSS/Canvas 属性实现动效（sin 呼吸、线性扫动等）
- 文件修改优先用 fedit 做局部替换（OLD/NEW 块），避免 cat > 覆盖触发机械闸
- 验收命令固定为 `npx tsc --noEmit && ffprobe ... | grep 25`，exit 0 即通过

③ 关键命令：
```bash
cd ~/lrn/out/vs_bonsai && fedit src/NEXT.md <<'FEDIT'
=== OLD ===
<旧条目>
=== NEW ===
<新条目>
FEDIT
cd ~/lrn/out/vs_bonsai && npx tsc --noEmit && ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4 | grep 25
```
