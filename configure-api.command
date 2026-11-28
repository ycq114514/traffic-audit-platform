#!/bin/bash
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
cd "$(dirname "${BASH_SOURCE[0]}")/traffic-audit-backend"
if [ ! -x .venv/bin/python ]; then
  echo 'Run start-backend.command once to install the local Python environment first.'
  exit 1
fi
.venv/bin/python -m scripts.configure_transcend
echo 'Restart the backend to use the saved API configuration.'
