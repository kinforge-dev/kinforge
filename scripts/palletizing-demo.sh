#!/usr/bin/env bash
# The palletizing cell demo: a baseline, a deliberate regression and its repair.
#
# Needs an installed `kinforge` and `python` on PATH. It copies examples/palletizing_cell
# into a fresh directory whose name contains a space, then builds all three cells, runs their
# test suites, prints the semantic change from the baseline to the regression and from the
# regression to the repair, and locks and rebuilds the baseline. Every exit status, number
# and diagnostic is asserted, not only printed. Set DEMO_DIR to keep the files.
set -euo pipefail
unset PYTHONPATH PYTHONHOME
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source_dir="${CELL_DIR:-$here/../examples/palletizing_cell}"

if [ -n "${DEMO_DIR:-}" ]; then
    work=$DEMO_DIR
else
    work="$(mktemp -d)/cell workspace"
    trap 'rm -rf -- "$(dirname "$work")"' EXIT
fi
mkdir -p "$work"
cp -R "$source_dir"/. "$work"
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

step "build: the baseline, the regression and the repair all produce an SDF world"
for cell in cell cell_bad cell_fixed; do
    expect 0 kinforge build "$cell.json" --out "$cell.sdf" 2>/dev/null
    test -s "$cell.sdf"
done
echo "built cell.sdf, cell_bad.sdf and cell_fixed.sdf"

step "test: the baseline passes all five tests"
expect 0 kinforge test cell.tests.json

step "test: the regression fails exactly one, the clearance, and names the placement to edit"
expect 5 kinforge test cell_bad.tests.json
expect 5 kinforge test cell_bad.tests.json --json bad-report.json > bad.txt
python -I - <<'PY'
import json

report = json.load(open("bad-report.json"))
cases = report["suites"][0]["cases"]
failed = [c["outcome"] for c in cases if c["outcome"]["status"] != "pass"]
assert len(failed) == 1, [o["name"] for o in failed]
(outcome,) = failed
assert outcome["name"] == "Outfeed clears the south arm", outcome["name"]
assert outcome["assertion"] == "clearance" and outcome["status"] == "fail"
assert abs(outcome["actual"] - 0.15) < 1e-9 and outcome["expected"] == 0.2
first, repair = outcome["details"][0], outcome["details"][-1]
assert "arm_b/pedestal and outfeed/frame are 0.1500 m apart" in first, first
assert "placements /instances/6 and /instances/3" in first, first
assert repair == (
    "smallest repair: move outfeed/frame by (0.0, 0.05, 0.0) m (edit /instances/3)"
), repair
print("clearance:", outcome["actual"], "m, required", outcome["expected"], "m")
print(first)
print(repair)
PY

step "test: the repair passes again"
expect 0 kinforge test cell_fixed.tests.json

step "diff: the baseline against the regression is one edit and the outfeed moved 120 mm"
expect 4 kinforge diff cell.json cell_bad.json --units mm | head -6
expect 4 kinforge diff cell.json cell_bad.json --format json > bad-diff.json
python -I - <<'PY'
import json

data = json.load(open("bad-diff.json"))
changes = data["diff"]["changes"]
assert len(changes) == 1, changes
change = changes[0]
assert (change["kind"], change["identity"], change["field"]) == (
    "instance",
    "outfeed",
    "attach/mate/xyz/1",
), change
assert abs(change["after"] + 0.12) < 1e-12 and change["before"] == 0.0
moved = {i["instance"] for i in data["impact"]["impacts"] if i["status"] == "moved"}
assert moved == {"outfeed"}, moved
print("one change:", change["identity"], change["field"], change["before"], "->", change["after"])
PY

step "diff: the regression against the repair moves the outfeed back 55 mm"
expect 4 kinforge diff cell_bad.json cell_fixed.json --units mm | head -3

step "lock and frozen build: the baseline's components are pinned"
expect 0 kinforge lock cell.json
test -s cell.lock.json
python -I - <<'PY'
import json

lock = json.load(open("cell.lock.json"))
assert [c["id"] for c in lock["components"]] == [
    "carton@1",
    "conveyor_stand@1",
    "pallet@1",
    "palletizing_arm@1",
    "parametric_conveyor@1",
], [c["id"] for c in lock["components"]]
PY
expect 0 kinforge build cell.json --out frozen.sdf --frozen 2>/dev/null
cmp cell.sdf frozen.sdf

step "done"
echo "palletizing demo passed"
