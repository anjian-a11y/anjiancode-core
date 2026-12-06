# 2026-10-23 06:42:07

①任务模式一句话：Remotion 多版本组件迭代中，通过保全闸脚本 + tsc 类型检查 + 渲染命令的三段式验收闭环，确保新组件不破坏旧组件且可成功产出视频。

②方法要点：
- 每次修改后必须跑完整验收链：`keep_abilities.py`（保全旧组件）→ `tsc --noEmit`（类型安全）→ `remotion render`（产物验证）。
- 若 tsc 报属性缺失（如 `Property 'font' does not exist`），用 Python 正则/replace 批量补全接口字段，而非手改多文件。
- 若渲染失败且 mtime 异常，先 `touch` 刷新相关文件时间戳，再重跑渲染。
- 验收命令输出需同时确认：保全闸通过、tsc 无错、渲染帧数 100% 完成且输出文件存在。

③关键命令：
```bash
cd ~/lrn/out/ai_history_video && \
python3 ~/lrn/ai/keep_abilities.py src/Composition_r3.tsx src/Composition_r4.tsx && \
npx tsc --noEmit && \
npx remotion render src/index.ts r4 out/video_r4.mp4 2>&1 | tail -15
```
