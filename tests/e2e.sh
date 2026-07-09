#!/usr/bin/env bash
# Full end-to-end verification on a Docker-capable machine (Debian 13 host or LXC).
#   tests/e2e.sh              # fresh setup + unit tests + autoplay acts 1-2
#   tests/e2e.sh all          # ... + autoplay ALL 30 missions (slow, ~1-2h)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ACTS="${1:-1,2}"

echo "==> [1/3] fresh install (setup.sh: venv + image + smoke test)"
"$HERE/setup.sh"

VENVPY="$HOME/.ansible-quest/venv/bin/python"

echo "==> [2/3] unit tests"
"$VENVPY" -m pip install --quiet pytest
"$VENVPY" -m pytest "$HERE/tests" -q

echo "==> [3/3] autoplay: play missions as a user would (acts: $ACTS)"
"$VENVPY" "$HERE/tests/autoplay.py" --acts "$ACTS"

echo
echo "E2E COMPLETE — the game loop is verified. Run 'quest start' to play for real."
