set -u
BIN=~/lrn/llama-prism-src/build/bin
MODEL=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
export LD_LIBRARY_PATH=$BIN
$BIN/llama-server -m $MODEL --host 127.0.0.1 --port 18099 -c 16384 -b 256 -ngl 99 -fa on -t 8 --no-webui --parallel 1 > ~/lrn/ai/t_req.log 2>&1 &
SP=$!
for i in $(seq 1 60); do curl -sf http://127.0.0.1:18099/health >/dev/null && break; sleep 2; done

echo "--- A: /completion + n_predict ---"
curl -s http://127.0.0.1:18099/completion -H 'Content-Type: application/json' \
 -d '{"prompt":"def fib(n):","n_predict":64,"temperature":0,"stream":false,"cache_prompt":false}' \
 | /usr/bin/python3 -c "import sys,json;d=json.load(sys.stdin);print('tokens_predicted',d.get('tokens_predicted'),'| timings',{k:round(v,2) if isinstance(v,float) else v for k,v in d.get('timings',{}).items()})"

echo "--- B: /v1/completions + max_tokens ---"
curl -s http://127.0.0.1:18099/v1/completions -H 'Content-Type: application/json' \
 -d '{"prompt":"def fib(n):","max_tokens":64,"temperature":0,"stream":false}' \
 | /usr/bin/python3 -c "import sys,json;d=json.load(sys.stdin);print('usage',d.get('usage'),'| timings',{k:round(v,2) if isinstance(v,float) else v for k,v in d.get('timings',{}).items()})"

kill $SP 2>/dev/null; sleep 2; kill -9 $SP 2>/dev/null
