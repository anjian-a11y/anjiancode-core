#!/bin/bash
# 宿主命名空间执行器：沙箱 /dev 被 tmpfs 盖住，GPU 只能从这里访问。
# 用法: run_host.sh <命令> [参数...]
exec docker exec strata-night nsenter -t 1 -a -- \
  env HOME=~ USER=anjian \
      LD_LIBRARY_PATH=~/lrn/llama-prism-src/build/bin \
      PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
  "$@"
