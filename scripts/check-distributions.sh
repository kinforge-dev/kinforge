#!/usr/bin/env bash
# Run from the repository root. Never install from a previous build.
set -euo pipefail
unset PYTHONPATH PYTHONHOME
root=$PWD
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
python -m build --sdist --wheel --outdir "$work/dist"
python -m twine check --strict "$work"/dist/*

cd "$work"
for artifact in "$work"/dist/*.whl "$work"/dist/*.tar.gz; do
    echo "Checking $(basename "$artifact")"
    (
        mkdir "$(basename "$artifact")"
        cd "$(basename "$artifact")"
        python -m venv env
        source env/bin/activate
        python -m pip install --no-cache-dir "$artifact"
        python -m pip check
        python -I - <<'PY'
import json
import sys
from importlib import metadata, resources, util
from pathlib import Path

import kinforge.cli

dist = metadata.distribution("kinforge")
print(dist.version, kinforge.cli.__file__)
assert Path(kinforge.cli.__file__).is_relative_to(sys.prefix)
assert util.find_spec("argcomplete") is None
assert util.find_spec("pytest") is None
assert dist.metadata["License-Expression"] == "Apache-2.0"
assert any(str(p).endswith(".dist-info/licenses/LICENSE") for p in dist.files)
for name, version in (("v0.json", "0.1"), ("v1.json", "1.0"), ("v1.1.json", "1.1")):
    path = resources.files("kinforge.schema").joinpath(name)
    print(path)
    assert json.loads(path.read_text())["properties"]["version"]["enum"] == [version]
component = resources.files("kinforge.schema").joinpath("component-v1.json")
assert json.loads(component.read_text())["properties"]["format"]["enum"] == [
    "kinforge.component/1"
]
PY
        kinforge --help
        kinforge build "$root/examples/industrial_arm.json" --out arm.sdf
        python -I - <<'PY'
import json
from pathlib import Path
from defusedxml.ElementTree import parse

assert parse("arm.sdf").find("model").get("name") == "arm1"
assert json.loads(Path("arm.arm1.joint_states.json").read_text())["joint_2_shoulder_pitch"] == 0.7
PY
        # The whole offline review workflow from this clean install, in a
        # directory whose name contains a space and with no repository paths.
        bash "$root/scripts/demo-workflow.sh"
        # Keep base-install assertions above independent from test tooling.
        python -m pip install "pytest>=7" "jsonschema>=4.18,<5"
        cp "$root/tests/test_schema_compatibility.py" .
        python -I -m pytest -q test_schema_compatibility.py
    )
done
