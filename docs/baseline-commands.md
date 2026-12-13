# Reproduce the Kinforge 1.1.1 audit

See the [observed results](baseline-1.1.1.md) for expected failures.
Run the first four blocks in sequence in one fresh Bash shell on Linux with Python 3.12,
Git and PyPI access. Start at the root of a clean clone at
`095860279b4ce743fe00090adbd4eb5c2a3b8a00`. The temporary directory printed
below holds the builds, virtual environments, logs and generated files.
The source tests run before building. No step writes to the checked-in goldens.

## Source and isolated installs

```bash
set -euo pipefail
unset PYTHONPATH PYTHONHOME
audit=$(mktemp -d)
echo "$audit"
git rev-parse HEAD
git branch --show-current
git tag --list
git ls-remote origin refs/heads/main 'refs/tags/*'
git diff --exit-code HEAD -- tests/golden
python3.12 -VV
python3.12 -m venv "$audit/dev"
source "$audit/dev/bin/activate"
runtime=(pydantic==2.14.4 argcomplete==3.9.1 defusedxml==0.7.1)
python -m pip install -q -e . pytest==9.2.0 pytest-cov pre-commit build==1.6.1 "${runtime[@]}"
python -m build --version
python -m pytest -q
git diff --exit-code HEAD -- tests/golden
mkdir "$audit/src"
git archive HEAD | tar -x -C "$audit/src"
cd "$audit/src"
python -m build >"$audit/build.log"
tail -1 "$audit/build.log"
cd "$audit"
python -m pip download --index-url https://pypi.org/simple --only-binary=:all: --no-deps kinforge==1.1.1
echo "ae0010495511272778285578aa3563e1d01aaf8b9e34e208a85d38d165f5cb2a  kinforge-1.1.1-py3-none-any.whl" | sha256sum -c -
for name in candidate published; do
  wheel=kinforge-1.1.1-py3-none-any.whl
  if [[ $name == candidate ]]; then wheel=src/dist/$wheel; fi
  python -m venv "$name"
  "$name/bin/python" -m pip install -q "$wheel" "${runtime[@]}"
  "$name/bin/python" -m pip check
  "$name/bin/python" -m pip freeze
done
```

## Wheel contents

Compare unpacked bytes by member name. The published digest above comes from
[PyPI release metadata](https://pypi.org/pypi/kinforge/1.1.1/json).
The isolated build selects setuptools from the range in pyproject.toml,
so its generator version and archive digest can vary.

```bash
python - <<'PY'
from zipfile import ZipFile
from difflib import unified_diff

wheel = "kinforge-1.1.1-py3-none-any.whl"
with ZipFile("src/dist/" + wheel) as candidate, ZipFile(wheel) as published:
    print(sorted(candidate.namelist()))
    print("unique paths", set(candidate.namelist()) ^ set(published.namelist()))
    for path in sorted(set(candidate.namelist()) & set(published.namelist())):
        a, b = candidate.read(path), published.read(path)
        if a != b:
            print(path, *unified_diff(a.decode().splitlines(), b.decode().splitlines()), sep="\n")
PY
```

## Installed commands and unchanged tests

Only the examples and tests are copied into each run directory. The wheel
environments receive pytest after the CLI probes. The direct loader call
prints its traceback to identify the exception class. Each CLI probe saves
stdout and stderr separately. Completion tracebacks contain environment-specific
paths, so compare their final lines manually.

```bash
sha256sum src/dist/*.whl *.whl
for name in dev candidate published; do
  (
    source "$audit/$name/bin/activate"
    mkdir "$name-run"
    cd "$name-run"
    cp -R ../src/examples ../src/tests .
    command -v kinforge
    python -c 'import kinforge.cli as c, importlib.metadata as m; print(m.version("kinforge"), c.__file__)'
    kinforge --help >help.txt
    kinforge build --help >build-help.txt
    printf '%s\n' '{"version":"9.9"}' >unknown.json
    python -c 'from kinforge.parser.loader import load_document; load_document("unknown.json")' || echo "loader exit $?"
    probe() {
      local label=$1 status=0
      shift
      kinforge "$@" >"$label.out" 2>"$label.err" || status=$?
      echo "$label exit $status"
      cat "$label.out" "$label.err"
    }
    probe readme build examples/kuka_like_arm_v1.json --out arm.sdf
    test ! -e arm.sdf
    probe unknown build unknown.json --out unknown.sdf
    test ! -e unknown.sdf
    probe completion completion --shell bash
    probe industrial build examples/industrial_arm.json --out arm.sdf
    ls arm.sdf arm.arm1.joint_states.json
    cat arm.arm1.joint_states.json
    for file in examples/*.json; do
      stem=$(basename "$file" .json)
      kinforge build "$file" --out "$stem.sdf"
      kinforge build "$file" --out "$stem.urdf"
    done
    sha256sum *.sdf *.urdf *.joint_states.json >outputs.txt
    wc -c *.err
    if [[ $name != dev ]]; then
      python -m pip install -q pytest==9.2.0
      python -m pytest -q tests
    fi
  )
done
cat candidate-run/{help,build-help,outputs}.txt
for name in dev published; do
  for file in candidate-run/*.txt candidate-run/*.out candidate-run/{readme,unknown,industrial}.err; do
    cmp "$file" "$name-run/${file##*/}"
  done
done
```

## Regression probes

These temporary inputs reproduce the [roadmap observations](https://github.com/kinforge-dev/kinforge/issues/6).
The printed results describe the baseline and do not define desired behavior.

```bash
for name in dev candidate published; do
  (cd "$name-run" && "../$name/bin/python" - <<'PY'
import json
from pathlib import Path
from defusedxml.ElementTree import parse
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.exporters.sdf import export_sdf
from kinforge.exporters.urdf import export_urdf
from kinforge.parser.loader import load_document

def arm():
    return json.loads(Path("examples/simple_arm.json").read_text())

def compile_case(data):
    Path("case.json").write_text(json.dumps(data))
    doc = load_document("case.json")
    return (compile_v0 if doc.version == "0.1" else compile_v1)(doc)

d = arm()
d["instances"].append(d["instances"][0].copy())
print("duplicate", list(compile_case(d).instances))
d = arm()
d["assemblies"][0]["root"] = "arm_link"
model = compile_case(d)
print("declared vs actual", model.instances["arm1"].root_body, model.graph().roots())
d = arm()
d["model"]["joints"].append(dict(name="reverse", type="fixed", parent="arm_link", child="arm_base"))
d["assemblies"][0]["joints"].append("reverse")
print("cycle roots", compile_case(d).graph().roots())
d = arm()
d["model"]["joints"][0]["axis"] = [0, 0, 0]
print("axis", compile_case(d).joints["arm1/shoulder"].axis)
d = json.loads(Path("examples/industrial_arm.json").read_text())
d["instances"][0]["initial_joints"]["joint_2_shoulder_pitch"] = 99
print("defaults", compile_case(d).instances["arm1"].initial_joints)
d = arm()
d["instances"].append(dict(d["instances"][0], name="arm2", namespace="arm2"))
model = compile_case(d)
export_sdf(model, "two.sdf")
export_urdf(model, "two.urdf", robot_name="two")
for m in parse("two.sdf").findall(".//model"):
    print(m.get("name"), [link.get("name") for link in m.findall("link")])
robot = parse("two.urdf")
print("roots", {n.get("name") for n in robot.findall("link")} -
      {n.get("link") for n in robot.findall("joint/child")})
PY
  )
done
```

## Compare repeat builds

After a second run, supply the two printed temporary paths as `first` and
`second` in Bash. This checks the candidate wheels separately from the PyPI
comparison above.

```bash
python - "$first" "$second" <<'PY'
import sys
from pathlib import Path
from zipfile import ZipFile

paths = [Path(run) / "src/dist/kinforge-1.1.1-py3-none-any.whl" for run in sys.argv[1:]]
with ZipFile(paths[0]) as a, ZipFile(paths[1]) as b:
    assert a.namelist() == b.namelist()
    for path in a.namelist():
        assert a.read(path) == b.read(path), path
        if a.getinfo(path).date_time != b.getinfo(path).date_time:
            print("timestamp changed", path)
PY
```
