# 2026-10-18 01:33:29

① 任务模式一句话：Remotion 项目动画参数微调（静态数据→动态函数 + 常量调参）并渲染验证。

② 方法要点：
- 静态像素/动画数组改为 `(step: number) => string[]` 函数，调用处传 `Math.floor(f / N) % 2` 驱动帧切换。
- 用 `fedit` 精确替换 OLD/NEW 块修改源码，避免整文件重写。
- 验收链：`tsc --noEmit` → `remotion render` → `ffprobe` 验证时长，最后 `rg` 确认改动落地。

③ 关键命令：
```bash
# 1. 修改源码（fedit 精确替换）
fedit ~/lrn/out/vs_bonsai/src/Composition.tsx <<'FEDIT'
=== OLD ===
const PIX = [ ... ];
=== NEW ===
const PIX = (step: number) => [ ... ];
FEDIT

# 2. 类型检查
cd ~/lrn/out/vs_bonsai && npx tsc --noEmit && echo TSC_OK

# 3. 渲染
cd ~/lrn/out/vs_bonsai && npx remotion render src/index.ts MyComposition out/video.mp4

# 4. 验收验证
cd ~/lrn/out/vs_bonsai && ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4 | grep 25
rg -n 'PIX\(Math|PL_GAP = 32|CHAR_GAP = 28' src/Composition.tsx
```
