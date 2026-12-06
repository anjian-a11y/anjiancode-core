# 2026-10-17 19:38:35

① 任务模式：React + react-three-fiber 动画视频逐节追加写入（多轮 append 构建完整 Composition.tsx，最终 tsc+ffmpeg 验收）。

② 方法要点：
- 按组件拆节（Background→Sidebar→IDEPanel→PixelRobot→ConveyorCard→ConveyorBelt→MyComposition），每轮 append 一节，用 `wc -c` + `grep -n "^function\|export const"` 校验累计字节与结构完整性
- 每节独立函数，props 显式声明类型，动画用 `useCurrentFrame()` + `interpolate`/`Easing`，布局常量（LAYOUT.sidebarW 等）前置定义
- 验收闸：`npx tsc --noEmit && ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4 | grep 25`，exit=0 且时长=25s 即通过

③ 关键命令：
```bash
# 追加一节
cat >> ~/lrn/out/ai_pipeline_video/src/Composition.tsx <<'EOF'
function Xxx(...) { ... }
EOF

# 校验结构
wc -c ~/lrn/out/ai_pipeline_video/src/Composition.tsx
grep -n "^function\|export const" ~/lrn/out/ai_pipeline_video/src/Composition.tsx

# 验收
npx tsc --noEmit && ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4 | grep 25
```
