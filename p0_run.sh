set -u
BIN=~/lrn/llama-prism-src/build/bin
MODEL=~/bigdata/gguf_dl/Ternary-Bonsai-2.5-27B-PQ2_0-mtp-fixed.gguf
OUT="${1:-~/lrn/ai/p0_dec}"; shift || true
export LD_LIBRARY_PATH=$BIN
mkdir -p "$OUT"
pkill -f "llama-server.*18099" 2>/dev/null; sleep 2
$BIN/llama-server -m $MODEL --host 127.0.0.1 --port 18099 -c 16384 -b 256 \
  -ngl 99 -fa on -t 8 --no-webui --parallel 1 "$@" > "$OUT/server.log" 2>&1 &
SP=$!
for i in $(seq 1 60); do curl -sf http://127.0.0.1:18099/health >/dev/null && break; sleep 2; done
echo "显存: $(awk '{printf "%.2f GB", $1/1073741824}' /sys/class/drm/card1/device/mem_info_vram_used)"
OUT="$OUT/probe.json" NPRED=256 NREQ=3 /usr/bin/python3 ~/lrn/ai/bonsai_decode_probe.py
kill $SP 2>/dev/null; sleep 2; kill -9 $SP 2>/dev/null
