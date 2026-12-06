# 2026-10-23 01:05:31

## 任务
将 Remotion 项目 `ai_history_video` 的 14 个内容块（12 场景 + contract + Composition_r1 + Root 注册）全部落地并生成最终视频产物 `out/video_r1.mp4`，工作目录 `~/lrn/out/ai_history_video`。

## 产物
- `~/lrn/out/ai_history_video/out/video_r1.mp4`（11.7 MB，5070 帧 @ 60fps，1920×1080）
- 验证方式：`npx tsc --noEmit`（编译通过）+ `npx remotion render src/index.ts r1 out/video_r1.mp4`（exit=0，Encoded 5070/5070）

## 关键命令
```bash
cd ~/lrn/out/ai_history_video

# 1. 编译检查
npx tsc --noEmit

# 2. 渲染视频（bg 启动，避免阻塞）
npx remotion render src/index.ts r1 out/video_r1.mp4 > /tmp/render_r1.log 2>&1 &
echo "render bg 启动 pid=$!"

# 3. 查询后台任务状态
ajobs

# 4. 检查渲染日志与产物
tail -5 /tmp/render_r1.log
stat -c '%Y %s' out/video_r1.mp4
ls -la out/

# 5. 最终验收（完整重跑）
npx tsc --noEmit && npx remotion render src/index.ts r1 out/video_r1.mp4
```

## 坑
- **`cat >` 覆盖被机械闸拒绝**：改用 `fedit` 非破坏式锚点替换修改 `src/index.ts`，先 `cat -A` 确认当前内容再执行唯一锚点替换。
- **bg 进程被 shell 回收**：`ajobs` 显示无后台任务时，bg 进程可能已被回收；需查 `/tmp/render_r1.log` 尾部日志和产物 mtime 判断是否实际完成，而非直接判定失败。
- **产物新鲜度闸**：render 产物 mtime 必须 > 源码最后修改时间（发车阈值），否则视为旧产物需重渲染。本次 `src/index.ts` mtime=1792688391，`video_r1.mp4` mtime=1792688516，满足新鲜度要求。
- **npm 版本警告**：npm v12.0.2 对 Node.js v22.22.1 有兼容警告，但不影响 tsc/render 实际执行，可忽略。
