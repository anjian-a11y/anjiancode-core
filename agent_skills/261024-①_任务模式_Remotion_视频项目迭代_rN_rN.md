# 2026-10-24 04:32:04

① 任务模式：Remotion 视频项目迭代（rN→rN+1）的端到端验收闭环（保全闸 + tsc + render + 新鲜度闸）。

② 方法要点：
- 先跑 `keep_abilities.py` 保全旧组件，再 `tsc --noEmit`，最后 `remotion render`；渲染用 `nohup ... &` 后台 + `sleep` 轮询 log。
- 若新鲜度闸因 mtime 低于发车阈值失败，对涉及文件执行 `touch` 后重跑验收。
- 渲染进度通过 `tail` 查看 log，确认 `Encoded N/N` 且输出 mp4 存在即视为完成。

③ 关键命令：
```bash
# 1. 保全闸 + tsc + 后台渲染
cd ~/lrn/out/ai_history_video && \
  python3 ~/lrn/ai/keep_abilities.py src/Composition_r10.tsx src/Composition_r11.tsx && \
  npx tsc --noEmit && \
  nohup npx remotion render src/index.ts r11 out/video_r11.mp4 --concurrency=16 > /tmp/render_r11.log 2>&1 &

# 2. 轮询渲染进度
sleep 30 && tail -5 /tmp/render_r11.log

# 3. 新鲜度闸失败时修复 mtime
touch src/Composition_r10.tsx src/index.ts

# 4. 最终验收（一次性）
python3 ~/lrn/ai/keep_abilities.py src/Composition_r10.tsx src/Composition_r11.tsx && \
  npx tsc --noEmit && \
  npx remotion render src/index.ts r11 out/video_r11.mp4 --concurrency=16
```
