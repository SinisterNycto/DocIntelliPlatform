#!/usr/bin/env bash
# Regenerate the Space's three generated files from backend/requirements.txt:
#   base.txt          backend/requirements.txt without its CPU-wheel index line
#   requirements.txt  the Space's Python 3.12 lock (what the Space builder installs, with Gradio)
#   overrides.txt     the pins the backend needs that the builder's Gradio forces to other versions
#                     (the launcher installs these into a side folder at start, see app.py)
# Why overrides: the builder installs gradio[oauth,mcp], whose `mcp` extra needs mcp<2 and
# pydantic<=2.12.5, while the backend runs mcp 2.x and a newer pydantic. The lock must satisfy the
# builder, so it uses the Gradio-compatible versions; overrides.txt lists the backend's own.
# Usage: UV=<uv binary> space/lock.sh   (CI uses uv from PATH; make space-lock passes the venv's)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
uv="${UV:-uv}"
work="$(mktemp -d)"
common=(--python-version 3.12 --python-platform x86_64-manylinux_2_28
  --index-strategy unsafe-best-match -q)

grep -v 'extra-index-url' "$here/../backend/requirements.txt" > "$here/base.txt"

cd "$here"
"$uv" pip compile requirements.in "${common[@]}" --emit-index-url \
  --override override-mcp.txt -o requirements.txt

# The backend's own resolution on the same platform and torch, without Gradio. uv keeps the pins of
# an existing output file, so seeding it with the image's lock makes only real differences show.
printf -- '-r %s\ntorch==2.13.0\n' "$here/base.txt" > "$work/backend.in"
cp "$here/../backend/requirements.lock" "$work/backend.txt"
"$uv" pip compile "$work/backend.in" "${common[@]}" -o "$work/backend.txt"

python3 make_overrides.py requirements.txt "$work/backend.txt" > overrides.txt
echo "wrote base.txt, requirements.txt and overrides.txt"
