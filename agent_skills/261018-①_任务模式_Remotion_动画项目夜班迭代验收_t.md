# 2026-10-18 03:27:40

① 任务模式：Remotion 动画项目夜班迭代验收（tsc 编译 + 渲染 + ffprobe 时长验证）
② 方法要点：
- 先 `npx tsc --noEmit` 确认零编译错误
- 再 `npx remotion render` 渲染视频
- 最后 `ffprobe` 验证输出时长与预期一致
③ 关键命令：
```bash
cd ~/lrn/out/vs_bonsai && npx tsc --noEmit && npx remotion render src/index.ts MyComposition out/video.mp4 2>&1 | tail -5 && ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4
```
