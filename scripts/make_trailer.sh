#!/usr/bin/env bash
# Rebuilds the product trailer from real captures of the running app. See docs/TRAILER.md.
#   scripts/make_trailer.sh                 full run: fresh server, capture, render, copy into frontend/public/trailer
#   scripts/make_trailer.sh --render-only   reuse the captures in the work dir, only re-render (text, timing and camera changes)
#   scripts/make_trailer.sh --draft         fast low-quality render for checking the timeline (does not copy into the app)
# Needs: ffmpeg, python3 with numpy + Pillow, node with playwright (set NODE_PATH if it is not next to the repo) and chromium,
# the backend virtualenv (PYTHON=...), and a built frontend (built here unless SKIP_BUILD=1).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="${TRAILER_WORK:-$ROOT/build/trailer}"
PORT="${TRAILER_PORT:-8953}"
PY="${PYTHON:-$ROOT/.venv/bin/python}"
RENDER_ONLY=0; DRAFT=0
for a in "$@"; do case "$a" in --render-only) RENDER_ONLY=1;; --draft) DRAFT=1;; *) echo "unknown option $a" >&2; exit 2;; esac; done
for c in ffmpeg node python3; do command -v "$c" >/dev/null || { echo "missing: $c" >&2; exit 1; }; done
mkdir -p "$WORK"

if [ "$RENDER_ONLY" = 0 ]; then
  [ -x "$PY" ] || { echo "backend python not found: $PY (set PYTHON=...)" >&2; exit 1; }
  if [ "${SKIP_BUILD:-0}" != 1 ]; then (cd "$ROOT/frontend" && npm run build); fi
  rm -rf "$WORK/state" "$WORK/shots" "$WORK/state.json"; mkdir -p "$WORK/state"
  # Local mode (the desktop's mode): the owner needs no password, and the release workflow is available, which the trailer shows.
  DRONECAD_STATE_DIR="$WORK/state" DRONECAD_AUTH=local JOB_BACKEND=thread PYTHONPATH="$ROOT/backend" \
    "$PY" -m uvicorn --factory dronecad.app.main:create_app --port "$PORT" >"$WORK/server.log" 2>&1 &
  SERVER=$!
  trap 'kill $SERVER 2>/dev/null || true' EXIT
  for i in $(seq 1 60); do curl -sf "http://localhost:$PORT/api/demo-project" >/dev/null && break; sleep 1; done
  node "$ROOT/scripts/trailer/capture.cjs" all "http://localhost:$PORT" "$WORK"
fi

node "$ROOT/scripts/trailer/overlays.cjs" "$WORK"
if [ "$DRAFT" = 1 ]; then
  python3 "$ROOT/scripts/trailer/render.py" "$WORK" "$WORK/draft" --draft
else
  python3 "$ROOT/scripts/trailer/render.py" "$WORK" "$WORK/out"
  mkdir -p "$ROOT/frontend/public/trailer"
  cp "$WORK"/out/dronecad-trailer* "$ROOT/frontend/public/trailer/"
  ls -l "$ROOT/frontend/public/trailer"
fi
