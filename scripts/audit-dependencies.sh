#!/usr/bin/env bash
# Resolve the actual runtime and completion dependencies, without CI tooling.
set -euo pipefail
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
python -m venv "$work/env"
"$work/env/bin/python" -m pip install ".[completion]"
"$work/env/bin/python" -m pip freeze --exclude kinforge > "$work/runtime.txt"
test -s "$work/runtime.txt"
pip-audit --cache-dir "$work/cache" --strict --disable-pip --no-deps -r "$work/runtime.txt"
