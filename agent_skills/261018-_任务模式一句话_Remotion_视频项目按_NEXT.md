# 2026-10-18 06:18:54

**任务模式一句话：** Remotion 视频项目按 NEXT.md 候选池逐条实现增强效果，tsc 编译 + Remotion 渲染 + ffprobe 时长校验三关验收。

**方法要点：**
- 按 NEXT.md 候选池顺序取未完成任务，用 fedit 原地标记（已完成）并追加新候选（机械闸拒 `cat >` 覆盖时用 fedit 追加）
- 每条实现后跑 `npx tsc --noEmit && npx remotion render src/index.ts MyComposition out/video.mp4 && ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4` 三关验收
- 纯文本收工会被拒，收工前必须附 exit 0 的验收命令证据

**关键命令：**
```bash
cd ~/lrn/out/vs_bonsai && npx tsc --noEmit && npx remotion render src/index.ts MyComposition out/video.mp4 && ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4
```
