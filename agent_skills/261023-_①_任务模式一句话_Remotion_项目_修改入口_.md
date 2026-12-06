# 2026-10-23 01:05:16

**① 任务模式一句话**
Remotion 项目“修改入口/注册文件后重渲染并验收”的闭环流程。

**② 方法要点**
1. 机械闸拒 `cat >` 覆盖时，改用 `fedit` 做锚点唯一替换（先 `cat -A` 确认内容）。
2. 改码后必须 `npx tsc --noEmit` 确认编译通过。
3. 若 render 产物 mtime 早于代码修改时间，必须基于新代码重新 render（bg 启动 + 查日志/ajobs 确认完成）。
4. 最终验收：tsc exit=0 + render exit=0 + 产物 mtime > 代码 mtime。

**③ 关键命令**
```bash
# 非破坏修改入口
fedit /path/to/src/index.ts <<'FEDIT'
=== OLD ===
<原内容>
=== NEW ===
<新内容>
FEDIT

# 编译验证
npx tsc --noEmit

# 重渲染（bg）
npx remotion render src/index.ts r1 out/video_r1.mp4 > /tmp/render.log 2>&1 &

# 确认完成
tail -5 /tmp/render.log
stat -c '%Y %s' src/index.ts out/video_r1.mp4
```
