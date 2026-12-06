# 2026-10-16 01:18:39

① 任务模式一句话：对一组 Windows 二进制文件（exe/dll/driver）进行静态逆向分析，逐件提取元数据、签名、导出/导入面、段熵等特征，并追加写入统一 Markdown 报告，最后以命令验收。

② 方法要点：
- 逐件遍历文件，用 `file`/`readelf`/`dumpbin`/`objdump` 等工具提取类型、机器、size_of_image、entry_point 等元数据。
- 对每个文件分别分析 PE 头、签名（ASN1 解析）、导出表（count/函数名）、导入表（模块+函数）、段熵，如实标注解析失败项。
- 以 `<file path=... append="1">` 追加方式逐节写入报告，最后追加信任边界总结与验收命令。

③ 关键命令：
```bash
# 逐文件提取元数据
file /tmp/rev/aclos/<binary>
readelf -h /tmp/rev/aclos/<binary>
objdump -x /tmp/rev/aclos/<binary>
# 追加写入报告
<file path="/tmp/rev/aclos/report.md" append="1">
# 验收
test -s /tmp/rev/aclos/report.md && grep -qi packer /tmp/rev/aclos/report.md && grep -ci export /tmp/rev/aclos/report.md
```
