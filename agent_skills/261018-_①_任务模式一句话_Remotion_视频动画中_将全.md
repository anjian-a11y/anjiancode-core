# 2026-10-18 05:13:05

**① 任务模式一句话**
Remotion 视频动画中，将全局状态变量（如打字强度）透传至 UI 组件，并驱动其 CSS 属性（亮度/阴影）实现动态视觉反馈。

**② 方法要点**
1. 在组件定义处接收新参数，并基于该参数计算视觉增强因子（如 `clamp01`）。
2. 将因子融入组件内部 CSS 属性（`background`、`boxShadow`）的字符串模板中。
3. 在调用处将父作用域的全局变量传入组件。
4. 执行 `tsc` 验证类型安全，`remotion render` 生成视频，`ffprobe` 校验时长。

**③ 关键命令**
```bash
# 1. 修改组件调用，传入状态变量
fedit src/Composition.tsx <<'FEDIT'
=== OLD ===
      <CodePanel f={f} />
=== NEW ===
      <CodePanel f={f} typing={maxTyping} />
FEDIT

# 2. 类型检查
npx tsc --noEmit

# 3. 后台渲染
nohup npx remotion render src/index.ts MyComposition out/video.mp4 > /tmp/render.log 2>&1 &

# 4. 验收
ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4
```
