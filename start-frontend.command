#!/bin/bash
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
cd "$(dirname "${BASH_SOURCE[0]}")/traffic-audit-frontend"
if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
  echo 'Please install Node.js 22 or newer, then run this script again.'
  exit 1
fi
node -e 'if (Number(process.versions.node.split(".")[0]) < 22) { console.error("Node.js 22 or newer is required by this launcher."); process.exit(1); }'
dependency_hash="$(shasum -a 256 package-lock.json | awk '{print $1}')"
if [ ! -f node_modules/.traffic-audit-lock-sha256 ] || [ "$(cat node_modules/.traffic-audit-lock-sha256)" != "$dependency_hash" ]; then
  npm ci
  printf '%s\n' "$dependency_hash" > node_modules/.traffic-audit-lock-sha256
fi
echo 'Frontend: http://127.0.0.1:5173'
exec npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
