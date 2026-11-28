#!/bin/bash
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
cd "$(dirname "${BASH_SOURCE[0]}")/traffic-audit-backend"

if [ ! -x .venv/bin/python ]; then
  python_bin=""
  for candidate in python3.12 python3.13 python3; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; raise SystemExit(sys.version_info < (3,12))' >/dev/null 2>&1; then
      python_bin="$candidate"
      break
    fi
  done
  if [ -z "$python_bin" ]; then
    echo 'Please install Python 3.12 or newer, then run this script again.'
    exit 1
  fi
  "$python_bin" -m venv .venv
fi

dependency_hash="$(shasum -a 256 requirements.lock | awk '{print $1}')"
if [ ! -f .venv/.requirements-sha256 ] || [ "$(cat .venv/.requirements-sha256)" != "$dependency_hash" ]; then
  .venv/bin/python -m pip install -r requirements.lock
  printf '%s\n' "$dependency_hash" > .venv/.requirements-sha256
fi

if [ ! -f .env ]; then
  cp .env.example .env
fi
first_database=0
if [ ! -f data/audit.db ]; then
  first_database=1
fi
.venv/bin/python -m audit_backend.manage init-db
if [ "$first_database" = 1 ]; then
  .venv/bin/python -m audit_backend.manage seed-demo
fi
echo 'Backend: http://127.0.0.1:8000/docs'
exec .venv/bin/python -m uvicorn audit_backend.main:app_factory --factory --host 127.0.0.1 --port 8000
