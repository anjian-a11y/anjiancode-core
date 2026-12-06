# 2026-10-18 02:39:49

① 任务模式：Remotion 视频项目夜班迭代（实现 NEXT.md 候选项 → 链式验收 → 更新 NEXT.md）

② 方法要点：
- 从 NEXT.md 取最高优先级 1-2 条实现，修改 Composition.tsx
- 链式验收：`tsc --noEmit && remotion render && ffprobe` 一条命令验证编译+渲染+时长
- 更新 NEXT.md 用 `fedit` 整文件替换（避免 `cat >` 被机械闸拒），划掉已完成项、保留未完成、补新想法按价值排序

③ 关键命令：
```bash
cd ~/lrn/out/vs_bonsai && npx tsc --noEmit && npx remotion render src/index.ts MyComposition out/video.mp4 2>&1 | tail -3 && ffprobe -v error -show_entries format=duration -of csv=p=0 out/video.mp4
```
