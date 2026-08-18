#!/bin/bash
# Start the Aster engine (local API + bundled UI) on 127.0.0.1.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${ASTER_PORT:-8765}"
exec "$ROOT/.venv/bin/python" -m uvicorn aster.main:app \
  --app-dir "$ROOT/backend" --host 127.0.0.1 --port "$PORT" "$@"
