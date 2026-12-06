# 2026-11-29 09:31:27

## 已办
已扫描并落盘 /tmp/gyro_flaw3/scan.jsonl（294 行 compact json，keys seq/ts/source/kind/content，content=payload.content[:50]）及 /tmp/gyro_flaw3/scan_done.txt（DONE），工作目录 /tmp/gyro_flaw3。

## 产物
/tmp/gyro_flaw3/scan.jsonl（wc -l=294, python3 json.loads 逐行校验 keys 含 content, bad=0）
/tmp/gyro_flaw3/scan_done.txt（cat=DONE）

## 关键命令
```bash
mkdir -p /tmp/gyro_flaw3 && python3 -c "import json;src='~/.bonsai_agent/sessions/slots/8fb564054f/s1129-014518.events.jsonl';out='/tmp/gyro_flaw3/scan.jsonl';f=open(out,'w');[f.write(json.dumps({'seq':d.get('seq'),'ts':d.get('ts'),'source':d.get('source'),'kind':d.get('kind'),'content':(d.get('payload') or {}).get('content','')[:50]},ensure_ascii=False)+'\n') for d in (json.loads(l) for l in open(src))];f.close();open('/tmp/gyro_flaw3/scan_done.txt','w').write('DONE')" && wc -l /tmp/gyro_flaw3/scan.jsonl && cat /tmp/gyro_flaw3/scan_done.txt && python3 -c "import json;ls=[json.loads(l) for l in open('/tmp/gyro_flaw3/scan.jsonl')];print('keys:',sorted(ls[0].keys()));print('n:',len(ls));print('bad:',sum(1 for x in ls if not isinstance(x.get('content'),str)))"
```

## 坑
- 相对路径拼 `/tmp/gyro_flaw3/../../.bonsai_agent/...` 落到 `/tmp/.bonsai_agent/...` 而非 `~/...`，改用绝对路径 `~/.bonsai_agent/sessions/slots/8fb564054f/s1129-014518.events.jsonl`。
- 首轮落盘字段名 `c` 不符 spec `content`，一次性全 294 行重写按 spec 字段名 `content`。
