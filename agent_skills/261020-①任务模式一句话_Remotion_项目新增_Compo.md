# 2026-10-20 21:10:32

①任务模式一句话：Remotion 项目新增 Composition 迭代（rN）的完整交付流程（实现→注册→编译→渲染→验收）。

②方法要点：
- 新建 `Composition_rN.tsx` 实现动画逻辑，在 `Root.tsx` 追加 import 别名 + JSX `<Composition id="rN" .../>` 注册块
- 用 `npx tsc --noEmit` 编译验证，`npx remotion render src/index.ts rN out/video_rN.mp4` 后台渲染
- `ffprobe` 校验分辨率/时长，确认 exit 0 即交付

③关键命令：
```bash
# 注册（fedit 追加 import + JSX 块）
fedit ~/lrn/out/vs_bonsai/src/Root.tsx <<'FEDIT'
=== OLD ===
      <Composition
        id="r40"
        component={MyCompositionR40}
        durationInFrames={1500}
        fps={30}
        width={1920}
        height={1080}
      />
    </>
=== NEW ===
      <Composition
        id="r40"
        component={MyCompositionR40}
        durationInFrames={1500}
        fps={30}
        width={1920}
        height={1080}
      />
      <Composition
        id="r41"
        component={MyCompositionR41}
        durationInFrames={1500}
        fps={30}
        width={1920}
        height={1080}
      />
    </>
FEDIT

# 编译验证
cd ~/lrn/out/vs_bonsai && npx tsc --noEmit 2>&1 | head -20

# 渲染
cd ~/lrn/out/vs_bonsai && npx remotion render src/index.ts r41 out/video_r41.mp4 2>&1 | tail -5

# 验收
ffprobe -v error -select_streams v:0 -show_entries stream=width,height,duration -of csv=p=0 out/video_r41.mp4 | grep -q 1920,1080,50.0
```
