#!/usr/bin/env bash
# The offline model review workflow on the packaged demo, from a clean install.
#
# Needs only an installed `kinforge` and `python` on PATH. It uses no repository
# paths and runs in a directory whose name contains a space. Every number and
# diagnostic code is asserted with `python -I`, not only the exit status. The
# commands match the README quick start. Set DEMO_DIR to keep the files.
set -euo pipefail
unset PYTHONPATH PYTHONHOME
start=$SECONDS

if [ -n "${DEMO_DIR:-}" ]; then
    work=$DEMO_DIR
else
    work="$(mktemp -d)/demo workspace"
    trap 'rm -rf -- "$(dirname "$work")"' EXIT
fi
mkdir -p "$work"
cd "$work"

step() { printf '\n== %s\n' "$*"; }
# Run a command and require an exact exit status: expect STATUS COMMAND...
expect() {
    local want=$1 got=0
    shift
    "$@" || got=$?
    if [ "$got" -ne "$want" ]; then
        echo "FAIL: '$*' exited $got, expected $want" >&2
        exit 1
    fi
}

step "init: the packaged demo, no repository paths"
kinforge init demo
test -s demo/dual_arm.json && test -s demo/dual_arm_moved.json

step "validate: the baseline is valid and writes nothing"
before=$(find . -type f | sort | tr '\n' ' ')
kinforge validate demo/dual_arm.json
test "$(find . -type f | sort | tr '\n' ' ')" = "$before"

step "inspect: right/marker relative to its own base is [0.4, 0, 0]"
kinforge inspect demo/dual_arm.json --frame right/marker --relative-to right/base \
    --format json > inspect.json
python -I - <<'PY'
import json

(frame,) = json.load(open("inspect.json"))["frames"]
assert frame["name"] == "right/marker", frame["name"]
x, y, z = frame["pose"]["translation"]
assert abs(x - 0.4) < 1e-9 and abs(y) < 1e-9 and abs(z) < 1e-9, (x, y, z)
print("right/marker in right/base:", [x, y, z])
PY

step "diff: the right arm moved 250 mm and nothing on the left did"
expect 4 kinforge diff demo/dual_arm.json demo/dual_arm_moved.json --units mm
expect 4 kinforge diff demo/dual_arm.json demo/dual_arm_moved.json --format json \
    > diff.json
python -I - <<'PY'
import json

data = json.load(open("diff.json"))
(change,) = data["diff"]["changes"]
assert (change["identity"], change["field"]) == ("right", "pose/xyz/0"), change
assert (change["before"], change["after"]) == (2.0, 2.25), change
moved = {i["entity"]: i["geometry"]["translation"] for i in data["impact"]["impacts"]}
assert set(moved) == {
    "right/arm_link", "right/base", "right/marker", "right/tool0"
}, sorted(moved)
assert not any(name.startswith("left/") for name in moved)
for name, (x, y, z) in moved.items():
    assert abs(x - 0.25) < 1e-9 and abs(y) < 1e-9 and abs(z) < 1e-9, (name, x, y, z)
print("moved by 0.25 m along x:", ", ".join(sorted(moved)))
PY

step "check: what a URDF cannot hold of this workcell"
expect 1 kinforge check demo/dual_arm.json --target urdf --format json > check.json
python -I - <<'PY'
import json

codes = {d["code"] for d in json.load(open("check.json"))}
assert {"KF402", "KF403", "KF404"} <= codes, sorted(codes)
print("findings:", ", ".join(sorted(codes)))
PY

step "lint: the baseline has no advisory findings"
kinforge lint demo/dual_arm.json | tee lint.txt
grep -q "0 findings" lint.txt

step "build: SDF for the whole cell and URDF for one arm, with sidecars"
mkdir out
kinforge build demo/dual_arm.json --out out/cell.sdf
kinforge build demo/dual_arm.json --out out/right.urdf --instance right
python -I - <<'PY'
import json
from pathlib import Path

from defusedxml.ElementTree import parse

out = Path("out")
assert sorted(p.name for p in out.iterdir()) == [
    "cell.left_arm.joint_states.json",
    "cell.right.joint_states.json",
    "cell.sdf",
    "right.right.joint_states.json",
    "right.urdf",
], sorted(p.name for p in out.iterdir())
models = parse(out / "cell.sdf").findall("world/model")
assert [m.get("name") for m in models] == ["left_arm", "right"]
assert json.loads((out / "cell.right.joint_states.json").read_text())["shoulder"] < 0
robot = parse(out / "right.urdf").getroot()
assert robot.tag == "robot" and robot.find("link[@name='right/base']") is not None
print("sidecars:", ", ".join(p.name for p in sorted(out.glob("*.json"))))
PY

step "the broken variants fail with their code and pointer"
for case in dual_arm_broken_shoulder:/model/joints/0/parent \
            dual_arm_broken:/model/frames/1/attached_to; do
    name=${case%%:*}
    pointer=${case#*:}
    expect 1 kinforge validate "demo/$name.json" --format json > broken.json
    CODE=KF201 POINTER=$pointer python -I - <<'PY'
import json
import os

(diagnostic,) = json.load(open("broken.json"))
assert diagnostic["code"] == os.environ["CODE"], diagnostic
assert diagnostic["pointer"] == os.environ["POINTER"], diagnostic
print(diagnostic["code"], diagnostic["pointer"])
PY
done

printf '\nOffline review workflow passed in %s s.\n' "$((SECONDS - start))"
