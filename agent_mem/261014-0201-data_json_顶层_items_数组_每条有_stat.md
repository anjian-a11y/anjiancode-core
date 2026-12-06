# 2026-10-14 02:01:41

任务：从 data.json 的 items 中筛选 status=active 条目，合并其 metadata.tags，去重并按字典序排序写入 tags.txt。
最终结果：tags.txt 已成功写入，包含 5 个排序后的唯一标签（beta, delta, epsilon, gamma, zeta），验收通过。
关键命令：`python3 -c "import json; d=json.load(open('data.json')); tags=set(); [tags.update(it['metadata']['tags']) for it in d['items'] if it.get('status')=='active']; open('tags.txt','w').write('\n'.join(sorted(tags)))"`
