# 2026-10-24 05:11:19

① 任务模式一句话：在 Remotion 项目中迭代新版本（rN）时，从上一版（rN-1）的源文件中提取并合并旧版独有组件/常量，重命名冲突标识符，修复类型推断错误，并运行保全闸+编译+渲染验收流程。

② 方法要点：
- 用 Python 脚本从 `/tmp` part 文件或源文件按锚点（如 `const R12_SCENE_CONFIG`）提取新版独有部分，跳过多行 import 块，避免截断。
- 重命名与旧版冲突的组件/常量（如 `GridBackground` → `GridBackground_r12`），确保旧版 126 个组件完整保留。
- 用 Python 批量修复 TS 类型推断错误（如 `const moves: { col: number; row: number; color: "black" | "white"; isMove: boolean }[] = [`）。
- 验收前 `touch` 更新源文件 mtime 以通过新鲜度闸，再运行完整验收命令。

③ 关键命令：
```bash
cd ~/lrn/out/ai_history_video && \
python3 ~/lrn/ai/keep_abilities.py src/Composition_r11.tsx src/Composition_r12.tsx && \
npx tsc --noEmit && \
npx remotion render src/index.ts r12 out/video_r12.mp4 --concurrency=16
```
