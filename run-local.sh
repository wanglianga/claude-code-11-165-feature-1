#!/usr/bin/env bash
# 本地一键启动（无 Docker 时）：构建前端 + 启动 FastAPI（托管前端与 API）。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"

echo "==> 构建前端"
cd "$ROOT/frontend"
/opt/node-22/bin/npm install --registry=https://registry.npmmirror.com
/opt/node-22/bin/npm run build

echo "==> 准备后端虚拟环境"
cd "$ROOT/backend"
[ -d .venv ] || /opt/python-3.12/bin/python3 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install -q -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt

export APP_FRONTEND_DIST="$ROOT/frontend/dist"
export APP_DB_PATH="${APP_DB_PATH:-$ROOT/data/app.db}"
mkdir -p "$ROOT/data"
echo "==> 启动 http://127.0.0.1:8000 （Ctrl+C 退出）"
exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
