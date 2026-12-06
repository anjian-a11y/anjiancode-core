# 2026-10-20 00:59:32

## 任务
实现 vs_bonsai 右面板滚动扫光峰值速度脉冲（r40 迭代），工作目录 ~/lrn/out/vs_bonsai

## 产物
~/lrn/out/vs_bonsai/out/video_r40.mp4（62,097,059 字节，时长 50.000000s）；验证方式：tsc --noEmit 0 错 + ffprobe 时长校验

## 关键命令
```bash
cd ~/lrn/out/vs_bonsai
npx tsc --noEmit
nohup npx remotion render src/index.ts r40 out/video_r40.mp4 > render_r40.log 2>&1 &
ffprobe -v error -show_entries format=duration -of csv=p=0 out/video_r40.mp4
```

## 坑
npm v12.0.2 与 Node.js v22.22.1 版本不兼容警告（不影响 tsc 执行，tsc_errors=0 即可忽略）
