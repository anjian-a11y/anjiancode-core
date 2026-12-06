# 2026-10-18 00:01:36

① 任务模式：用 Remotion 分段写入 React/TS 动画代码文件，逐节追加函数组件，最终 tsc 编译校验 + remotion 渲染 + ffprobe 时长验证。

② 方法要点：
- 将完整动画拆分为多个独立函数组件（Sidebar、Background、ConveyorBelt、PixelRobot、ConveyorCard、MyComposition），按逻辑顺序分节写入同一文件，避免单次命令过长。
- 每节用 `python3 -c "content = '''...'''"` 追加写入，保持 JSX/TS 语法完整，避免引号冲突。
- 写入全部完成后先 `npx tsc --noEmit` 做静态检查，再 `npx remotion render` 渲染，最后 `ffprobe` 验证输出时长与规格一致。

③ 关键命令：
```bash
# 分段写入（示例：追加一个组件函数）
python3 -c "
content = '''
function MyComponent({ frame }: { frame: number }) {
  return <div>...</div>;
}
'''
with open('src/index.ts', 'a') as f:
    f.write(content)
"

# 编译校验
cd ~/lrn/out/ai_pipeline_video && npx tsc --noEmit 2>&1

# 渲染
cd ~/lrn/out/ai_pipeline_video && npx remotion render src/index.ts MyComposition out/video.mp4 2>&1 | tee /tmp/render_log.txt

# 时长验证
ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4
```
