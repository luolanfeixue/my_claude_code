#!/usr/bin/env bash
# 本地与 CI 共用的检查入口。.github/workflows/ci.yml 执行的就是这个脚本。
#
# 两步, 任何一步失败都以非零退出码结束:
#   1. 单元测试
#   2. 离线评测, 并与 evals/baseline.json 对比 (退步则失败)
#
# 本地运行前, 先激活装有 anthropic、python-dotenv、requests、pytest 的 Python 环境, 例如:
#   PATH=/opt/miniconda3/envs/hhl/bin:$PATH bash ci.sh
set -euo pipefail

cd "$(dirname "$0")/mini_cluade_code"

echo "== 单元测试 =="
python -m pytest test -q -p no:cacheprovider

echo
echo "== 离线评测与基线对比 =="
python evals/run_evals.py
