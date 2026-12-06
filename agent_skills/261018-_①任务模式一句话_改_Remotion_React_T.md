# 2026-10-18 01:12:23

**①任务模式一句话**
改 Remotion(React+TS) 视频工程源码后，需完成"核验落盘→批量补丁→类型检查→渲染→多重验收"的闭环。

**②方法要点**
- 不轻信"已改动"，先用 `rg`/`sed` 逐处核对关键常量/网格是否真落盘（本例 PIX 未落盘），确认后再动手。
- 先 `cp` 备份，再用 `fedit` heredoc 一次性打**全量**补丁（多 OLD/NEW 段），避免碎片化反复改。
- 依次 `tsc --noEmit` 过类型，`remotion render` 出片；验收用 `ffprobe` 查时长、`stat` 查 mtime 新鲜度、`remotion still` 抽帧目视三步齐上。

**③关键命令**
```bash
# 1) 核验关键点是否落盘
rg -n "PIX|ROBOT_X\[k\]|8\*cell|SPEED
