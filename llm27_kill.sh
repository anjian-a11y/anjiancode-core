#!/bin/bash
# 27B 专用清场：pattern 只写在文件里，不出现在调用方 cmdline（避免 pkill 自杀）
pkill -9 -f "llama.cpp-dspine/build/bin/llama-server" 2>/dev/null
pkill -9 -f "llama-server -m ~/bigdata2" 2>/dev/null
sleep 2
exit 0
