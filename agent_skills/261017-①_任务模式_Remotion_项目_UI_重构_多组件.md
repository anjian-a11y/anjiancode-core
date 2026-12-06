# 2026-10-17 18:18:47

① 任务模式：Remotion 项目 UI 重构（多组件动画逻辑修复+渲染验证）
② 方法要点：先 `cat` 源文件确认现状与导出名；用 Python 脚本整体重写 TSX 避免手动编辑风险；`npx tsc --noEmit` 零错误校验；`npx remotion render` 时严格匹配组件导出名；`ffprobe` 验证输出时长/分辨率。
③ 关键命令：
```bash
cd ~/lrn/out/ai_pipeline_video && npx tsc --noEmit && npx remotion render src/index.ts MyComposition out/video.mp4 && ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4
```
