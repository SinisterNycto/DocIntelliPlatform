#!/usr/bin/env bash
# Assemble the Hugging Face Space's files into one folder (docs/deploy.md, section 2):
# the launcher, its lock, the overrides, packages.txt and the Space README at the root, and backend/app only.
# Usage: space/stage.sh <out_dir>   (the folder must be new or empty; make space-push uses a
# fresh temporary folder each time, so nothing is ever deleted here)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(dirname "$here")"
out="${1:?usage: stage.sh <out_dir>}"

if [ -e "$out" ] && [ -n "$(ls -A "$out")" ]; then
  echo "stage.sh: $out is not empty; pass a new or empty folder" >&2
  exit 1
fi
mkdir -p "$out/backend"
cp "$here/app.py" "$here/requirements.txt" "$here/overrides.txt" "$here/packages.txt" \
  "$here/README.md" "$out/"
rsync -a \
  --exclude '__pycache__' --exclude '*.pyc' --exclude '.env*' --exclude '.venv' \
  --exclude 'tests' --exclude 'data' --exclude '.pytest_cache' --exclude '.ruff_cache' \
  "$repo/backend/app" "$out/backend/"
echo "staged the space in $out"
