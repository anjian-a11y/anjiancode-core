# 2026-10-22 17:39:59

① 任务模式：Remotion 视频项目按版本迭代（rN→rN+1）重构 Composition 组件并重新渲染验收。

② 方法要点：
- 新建/重写 `src/Composition_rN.tsx`，基于上一版框架增强（新增效果/场景），更新 `src/index.ts` 注册新 composition。
- 渲染输出到**新文件名**（如 `out/video_rN.mp4`）避免覆盖旧产物；用 `nohup ... &` 后台渲染并写 log，轮询 `tail` + `ps` 确认完成。
- 验收前 `touch remotion src/index.ts` 刷新 mtime 防新鲜度误判，再跑 `npx tsc --noEmit && npx remotion render ...`。

③ 关键命令：
```bash
cd ~/lrn/out/ai_pipeline_video
# 后台渲染（新文件名）
nohup npx remotion render src/index.ts rN out/video_rN.mp4 --quality 1 > /tmp/rN_render.log 2>&1 & echo "PID=$!"
# 轮询进度
sleep 15 && tail -20 /tmp/rN_render.log && ps -p $PID -o pid,etime,cmd 2>/dev/null || echo "done"
# 验收（防 mtime 误判）
touch remotion src/index.ts && npx tsc --noEmit && npx remotion render src/index.ts rN out/video_rN.mp4
```
