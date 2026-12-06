# 2026-10-18 04:04:33

① 任务模式：React/TSX 组件内多元素包裹（如卡片+粒子特效）的 JSX 结构改造。
② 方法要点：
- 将 `return (` 改为 `return (<React.Fragment key={i}>`（避免未导入 Fragment）。
- 在原有主元素 `</div>` 后插入新特效代码块。
- 将闭合 `</Fragment>` 改为 `</React.Fragment>`。
- 每次 fedit 后执行 `npx tsc --noEmit` 验证编译。
③ 关键命令：
```bash
cd ~/lrn/out/vs_bonsai && fedit src/Composition.tsx <<'FEDIT'
=== OLD ===
    return (
=== NEW ===
    return (<React.Fragment key={i}>
FEDIT
fedit src/Composition.tsx <<'FEDIT'
=== OLD ===
    </Fragment>
=== NEW ===
    </React.Fragment>
FEDIT
npx tsc --noEmit
```
