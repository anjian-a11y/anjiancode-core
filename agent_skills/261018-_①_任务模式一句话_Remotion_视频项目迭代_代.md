# 2026-10-18 03:38:41

**① 任务模式一句话**
Remotion 视频项目迭代：代码修改 → tsc 编译 → 渲染 → 时长验证 → 候选池更新。

**② 方法要点**
- 修改 `src/Composition.tsx` 后先 `npx tsc --noEmit` 确认 0 错误，再渲染。
- 渲染命令：`npx remotion render src/index.ts MyComposition out/video.mp4`，日志重定向 `/tmp/render_log.txt`。
- 验证时长：`ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4`，期望 `25.000000`。
- 候选池用 `fedit` 整文件替换 `src/NEXT.md`（避免 `cat >` 覆盖风险），划掉已完成项，保留并按价值排序。

**③ 关键命令**
```bash
# 编译检查
cd ~/lrn/out/vs_bonsai && npx tsc --noEmit

# 渲染
cd ~/lrn/out/vs_bonsai && npx remotion render src/index.ts MyComposition out/video.mp4 2>&1 | tee /tmp/render_log.txt

# 时长验证
cd ~/lrn/out/vs_bonsai && ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4

# 候选池更新（fedit 整文件替换）
cd ~/lrn/out/vs_bonsai && fedit src/NEXT.md <<'FEDIT'
=== OLD ===
<旧内容>
=== NEW ===
<新内容>
FEDIT
```
