# 2026-10-18 05:57:42

① 任务模式：React/Remotion 动画项目夜班自续循环——从 NEXT.md 候选池选 2 项小优化，修改源码后 tsc 编译+渲染+ffprobe 时长验收，最后更新 NEXT.md 划掉已完成项。

② 方法要点：
- 先 sed 读目标模块确认当前实现，再 fedit 精准替换（OLD/NEW 块），避免全文件重写
- 修改后依次跑 `npx tsc --noEmit` → `npx remotion render` → `ffprobe` 验证时长，全部 exit 0 才算通过
- 验收通过后 fedit 更新 NEXT.md，划掉已完成候选，保留剩余

③ 关键命令：
```bash
cd ~/lrn/out/vs_bonsai
# 1. 读模块确认现状
sed -n '335,360p' src/Composition.tsx
# 2. 精准替换
fedit src/Composition.tsx <<'FEDIT'
=== OLD ===
<原代码块>
=== NEW ===
<新代码块>
FEDIT
# 3. 验收三连
npx tsc --noEmit 2>&1 | tail -5
npx remotion render src/index.ts MyComposition out/video.mp4 2>&1 | tail -5
ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4 | grep 25
# 4. 更新 NEXT.md
fedit src/NEXT.md <<'FEDIT'
=== OLD ===
<含待办项的原文>
=== NEW ===
<划掉已完成项后的新内容>
FEDIT
```
