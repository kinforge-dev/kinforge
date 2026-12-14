#!/usr/bin/env bash
# The palletizing cell demo: a baseline, a deliberate regression and its repair.
#
# Needs an installed `kinforge`, `python` and `git` on PATH, and runs from a checkout (it uses
# scripts/model_review.py). It copies examples/palletizing_cell into a fresh directory whose
# name contains a space, then builds all three cells, runs their test suites, prints the
# semantic change from the baseline to the regression and from the regression to the repair,
# summarizes each edit the way the pull request job does (scripts/model_review.py on a
# scratch git repository), and locks and rebuilds the baseline. Every exit status, number and
# diagnostic is asserted, not only printed. Set DEMO_DIR to keep the files.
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

step "model review: the pull request summary of each edit (scripts/model_review.py on a scratch git repository)"
review="$here/model_review.py"
command -v git >/dev/null || { echo "FAIL: the model review step needs git on PATH" >&2; exit 1; }
test -f "$review" || { echo "FAIL: $review not found (run the demo from a checkout)" >&2; exit 1; }
repo="$work/review repo"
mkdir -p "$repo/cell"
cp -R parts "$repo/cell/parts"
git -C "$repo" init -q
commit() {
    cp "$1" "$repo/cell/cell.json"
    git -C "$repo" add -A
    git -C "$repo" -c user.name=demo -c user.email=demo@example.invalid commit -q -m "$2"
}
commit cell.json "the baseline cell"
commit cell_bad.json "slide the outfeed 120 mm"
commit cell_fixed.json "repair the clearance"
expect 0 python "$review" HEAD~2 HEAD~1 review-bad --repo "$repo"
expect 0 python "$review" HEAD~1 HEAD review-fixed --repo "$repo"
head -17 review-bad/summary.md
python -I - <<'PY'
import json

for name, before, after in (
    ("review-bad", "0 -\\> -0.12 m", None),
    ("review-fixed", "-0.12 -\\> -0.065 m", None),
):
    summary = open(f"{name}/summary.md").read()
    assert "1 model file(s) changed, 0 failing." in summary, summary[:200]
    assert "### cell/cell.json (modified, ok)" in summary
    row = f"| instance | outfeed | change | attach/mate/xyz/1 | {before} | /instances/3/attach/mate/xyz/1 |"
    assert row in summary, row
    data = json.load(open(f"{name}/review.json"))
    (file,) = data["files"]
    assert file["path"] == "cell/cell.json" and file["ok"] is True, file
    moved = {i["instance"] for i in file["report"]["impact"]["impacts"] if i["status"] == "moved"}
    assert moved == {"outfeed"}, moved
print("the summaries name the outfeed and /instances/3/attach/mate/xyz/1")
PY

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
