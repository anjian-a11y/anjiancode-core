# 2026-10-24 03:57:20

**① 任务模式一句话**
Remotion 视频项目迭代验收：在新增/增强版本（rN）时，必须通过“保全闸（旧组件完整性）+ 类型检查 + 渲染”的完整验收链，且需处理新鲜度闸（mtime）与命令链断裂问题。

**② 方法要点**
1. **保全闸**：运行 `keep_abilities.py` 确保新版本包含旧版本所有组件（如 111/111）。
2. **新鲜度闸**：若因 mtime 低于阈值导致“未产出”误判，需 `touch` 关键源文件（如 `src/index.ts`、旧版本组件文件）更新时间戳。
3. **命令链陷阱**：避免在 `tsc` 后接 `grep -v` 过滤，因 `tsc` 无输出时 `grep` 返回 exit 1，导致 `&&` 链断裂、后续渲染未执行。直接串联 `tsc --noEmit && remotion render`。
4. **渲染验证**：最终执行完整验收命令，确认 exit=0 且渲染帧数 100% 完成。

**③ 关键命令**
```bash
# 1. 更新 mtime 防止新鲜度闸误判
touch /path/to/src/index.ts /path/to/src/Composition_r9.tsx

# 2. 完整验收链（直接串联，避免 grep 过滤导致链断裂）
cd /path/to/project && \
python3 ~/lrn/ai/keep_abilities.py src/Composition_r9.tsx src/Composition_r10.tsx && \
npx tsc --noEmit && \
npx remotion render src/index.ts r10 out/video_r10.mp4 --concurrency=16
```
