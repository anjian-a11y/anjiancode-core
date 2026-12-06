# 2026-10-17 01:45

**① 任务模式一句话**
PE 加壳样本（PECompact/UPX/ASPack/MEW/MPRESS 等）在 Linux 上脱壳：unipacker unicorn 模拟执行壳代码到 OEP 后 dump + IAT 重建，全程无需 Windows。

**② 方法要点**
1. 壳检测零成本：unipacker 自带 `packer_signatures.yar`（yara 规则），`Sample(path)` 构造即自动识别壳型并挂对应 unpacker（PECompact→ImportRebuilderDump）。
2. 核心是 `UnpackerEngine(sample, dst)`：起线程跑 `engine.emu` 模拟执行，到 OEP 触发 dump，SimpleClient 的 event 控制完成信号。壳型未知走 AutomaticDefaultUnpacker 通用模拟。
3. 依赖：`pip install --break-system-packages --proxy http://127.0.0.1:17891 unipacker`（PEP 668 系统需 break；直连下载不完整必须走 0dcloud 代理）。
4. 坑：`python3 -m unipacker.shell` 在新版 cmd2 下崩（color kwarg），走 lib API 不走 shell。
5. 产出验证：dump 文件应大于原文件（节区展开），`assert not os.path.exists(sample.unpacker.dumper.brokenimport_dump_file)` 防 IAT 重建半成品。
6. .sys 驱动（subsystem=3）用户态模拟可能不通（DriverEntry 内核态），届时转 Ghidra 静态分析壳 stub；用户态 PE 先走本 SOP。

**③ 关键命令**
```python
import threading, os
from unipacker.core import Sample, SimpleClient, UnpackerEngine

sample = Sample("packed.exe")            # yara 自动识别壳
print(sample.unpacker.name)              # 'PECompact' / 'upx' / ...
event = threading.Event()
engine = UnpackerEngine(sample, "unpacked.exe")
engine.register_client(SimpleClient(event))
threading.Thread(target=engine.emu).start()
event.wait(); engine.stop()
print(os.path.getsize("unpacked.exe"))
```
```bash
# 1017 冒烟实证：date.exe(128K, 无壳) → unpacked.exe(200K) 落盘成功
```

**④ 失败升级路径**
- 模拟卡死（反调试/反虚拟机壳）→ Ghidra headless 静态分析壳 stub（语料: ghidra 仓 + al-khaser 反分析技术清单）
- 用户态模拟不通 → 查 subsystem：驱动转静态；用户态查架构 x86/x64 是否匹配
- 相关语料已入 code.db：unipacker/open-reverselab(kb/pe-reverse)/al-khaser/ScyllaHide/Steamless/DIE
