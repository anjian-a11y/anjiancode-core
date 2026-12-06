# 2026-10-18 01:24:36

**① 任务模式一句话**
Remotion 像素动画视频生成与验收：修改源码后重渲染，并执行“编译+渲染+时长+新鲜度”四步验收链。

**② 方法要点**
1. 修改源码后必须重渲染，确保产物 mtime 大于发车时间戳（新鲜度闸）。
2. 验收链固定四步：`tsc --noEmit` 编译检查 → `remotion render` 渲染 → `ffprobe` 验证时长 → `stat` 验证文件时间戳。
3. 时长验证使用 `ffprobe -v error -show_entries format=duration -of csv=p=0` 并 grep 目标秒数。

**③ 关键命令**
```bash
cd ~/lrn/out/vs_bonsai && npx tsc --noEmit 2>&1 | tail -1 && npx remotion render src/index.ts MyComposition out/video.mp4 2>&1 | tail -5 && ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4 && stat -c '%Y' out/video.mp4 && date +%s
```
