set -u
BIN=~/lrn/llama-prism-src/build/bin
MODEL=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
export LD_LIBRARY_PATH=$BIN
$BIN/llama-server -m $MODEL --host 127.0.0.1 --port 18099 -c 16384 -b 256 -ngl 99 -fa on -t 8 --no-webui --parallel 1 > ~/lrn/ai/t4.log 2>&1 &
SP=$!
for i in $(seq 1 60); do curl -sf http://127.0.0.1:18099/health >/dev/null && break; sleep 2; done
LONG='请详细解释 Transformer 中自注意力机制的完整计算过程，包括查询、键、值三个投影矩阵各自的作用，缩放点积的每一步，softmax 归一化为什么必需，以及多头注意力相对于单头的实际收益。接着说明位置编码的几种主流做法及其取舍，再讨论因果掩码在训练和推理阶段的差异。最后谈谈长上下文场景下注意力复杂度的瓶颈，以及业界常用的几种缓解手段各自的代价。'
PJ=$(/usr/bin/python3 -c "import json,sys;print(json.dumps(sys.argv[1]))" "$LONG")
for variant in '"ignore_eos":true' '"ignore_eos":true,"repeat_penalty":1.05' '"ignore_eos":false'; do
  printf "%-42s " "$variant"
  curl -s http://127.0.0.1:18099/completion -H 'Content-Type: application/json' \
    -d "{\"prompt\":$PJ,\"n_predict\":256,\"temperature\":0,$variant}" \
    | /usr/bin/python3 -c "import sys,json;d=json.load(sys.stdin);t=d.get('timings',{});print(f\"pred={t.get('predicted_n')} tok/s={t.get('predicted_per_second',0):.1f}\")"
done
kill $SP 2>/dev/null; sleep 2; kill -9 $SP 2>/dev/null
