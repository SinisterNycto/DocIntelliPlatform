#!/usr/bin/env bash
# Fails if any installed package is GPL or AGPL (the project is MIT; see docs/architecture.md D16).
# Run from backend/ with the project's environment active (CI) or via .venv/bin on PATH.
set -euo pipefail
pip-licenses --from=mixed --partial-match --fail-on="GPL;Affero" --format=plain >/dev/null
echo "licenses ok: no GPL/AGPL packages installed"
