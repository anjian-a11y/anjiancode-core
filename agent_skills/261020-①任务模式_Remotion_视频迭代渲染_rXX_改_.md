# 2026-10-20 23:04:40

①任务模式：Remotion 视频迭代渲染（rXX）：改 TSX → nohup 后台渲染 → 轮询等待 → ffprobe 验证时长 → fedit 更新 NEXT.md 打勾。

②方法要点：
- 新建 Composition_rXX.tsx（基于上一版复制），仅改目标逻辑，不碰旧文件。
- 渲染用 `nohup npx remotion render ... > /tmp/render_rXX.log 2>&1 &`，ajobs 不登记属正常（孤儿进程）。
- 轮询用 `for i in $(seq 1 N); do sleep 10; ... done`，以输出 mp4 文件存在为完成信号，而非日志 100%。
- 完成后 `ffprobe` 验证 duration 匹配预期，`fedit` 用 `=== OLD ===/=== NEW ===` 精确替换 NEXT.md 对应条目并追加 `——rXX 完成`。

③关键命令：
```bash
# 启动渲染
nohup npx remotion render src/Composition_r42.tsx --render-file out/video_r42.mp4 > /tmp/render_r42.log 2>&1 &

# 轮询等待（上限10次×10s）
for i in $(seq 1 10); do sleep 10; if [ -f ~/lrn/out/vs_bonsai/out/video_r42.mp4 ]; then echo "FILE_DONE"; break; fi; done

# 验证时长
ffprobe -v error -show_entries format=duration -of csv=p=0 ~/lrn/out/vs_bonsai/out/video_r42.mp4

# 更新 NEXT.md
fedit ~/lrn/out/vs_bonsai/src/NEXT.md <<'FEDIT'
=== OLD ===
- [小] 传送带卡片颜色随 typing 峰值变化（cyan→purple 插值，与粒子/机器人扫描光一致）
=== NEW ===
- [x] 传送带卡片颜色随 typing 峰值变化（typing>0.7 区间内 cyan→purple 插值，与粒子/机器人扫描光一致）——r42 完成
FEDIT
```
