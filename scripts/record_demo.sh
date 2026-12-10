#!/usr/bin/env bash
# Render assets/demo.gif with vhs from a real offline flowdag run.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PATH="$ROOT/.venv/bin:${HOME}/go/bin:${PATH}"
if ! command -v vhs >/dev/null 2>&1; then
  echo "vhs not found; install from https://github.com/charmbracelet/vhs" >&2
  exit 1
fi
if ! command -v flowdag >/dev/null 2>&1; then
  echo "flowdag not on PATH; run: pip install -e '.[dev]' from repo root" >&2
  exit 1
fi
TAPE_RENDERED="/tmp/flowdag-demo.tape"
sed "s|REPO_ROOT|${ROOT}|g" "$ROOT/assets/demo.tape" > "$TAPE_RENDERED"
(cd "$ROOT" && vhs "$TAPE_RENDERED")
rm -f "$TAPE_RENDERED"
echo "Wrote $ROOT/assets/demo.gif"