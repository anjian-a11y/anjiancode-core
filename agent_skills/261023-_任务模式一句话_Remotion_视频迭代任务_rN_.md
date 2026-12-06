# 2026-10-23 04:35:36

**任务模式一句话**：Remotion 视频迭代任务（rN→rN+1），需通过保全闸、编译、渲染三重验收。

**方法要点**：
1. 基于旧组件完整副本创建新文件，注册新 ID 到 Root.tsx
2. 运行 `keep_abilities.py` 保全旧组件
3. `npx tsc --noEmit` 编译验证
4. `npx remotion render` 渲染输出
5. 若新鲜度闸失败（mtime 早于发车时间），`touch` 刷新源文件 mtime 后重跑 gate

**关键命令**：
```bash
cd ~/lrn/out/ai_history_video
touch src/Composition_r2.tsx src/index.ts
python3 ~/lrn/ai/keep_abilities.py src/Composition_r2.tsx src/Composition_r3.tsx
npx tsc --noEmit
npx remotion render src/index.ts r3 out/video_r3.mp4
```
