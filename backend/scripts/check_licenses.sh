#!/usr/bin/env bash
# Fails if any installed package is GPL or AGPL (the project is MIT; see docs/architecture.md D16).
# Run from backend/ with the project's environment active (CI) or via .venv/bin on PATH.
#
# One exemption: scipy. scipy itself is BSD-3-Clause, but its Linux wheels bundle the
# libgfortran and libquadmath runtime libraries, whose licence text (GPL-3.0-or-later WITH
# GCC-exception-3.1) is appended to scipy's. The GCC Runtime Library Exception permits
# redistributing those libraries with non-GPL software, so the match is a false positive.
# Only scipy is exempted; every other package stays gated.
set -euo pipefail
pip-licenses --from=mixed --partial-match --fail-on="GPL;Affero" --format=plain --ignore-packages scipy >/dev/null
echo "licenses ok: no GPL/AGPL packages installed (scipy exempted, see comment)"
