# Kinforge checks

[CI](ci.yml) runs on pull requests and pushes to main or master, and every
Monday at 06:00 UTC with freshly resolved dependencies. Jobs use read-only
repository access, no saved checkout credentials and no publishing secrets.
New pushes cancel obsolete PR checks. The matrix keeps running after failures.

## Reproduce locally

Start in the repository root with a fresh virtual environment for each Python
version. Run the same suite on CPython 3.10 through 3.15.

```bash
python -m pip install -e ".[test]"
python -m pytest tests -q --junitxml=reports/tests.xml \
  --cov=kinforge --cov-branch --cov-report=term-missing \
  --cov-report=json:reports/coverage.json --cov-report=xml:reports/coverage.xml \
  --cov-report=html:reports/html
git diff --exit-code -- tests/golden
test -z "$(git status --porcelain -- tests/golden)"
python scripts/check_coverage.py reports/coverage.json
```

Download the per-interpreter reports from the Actions run for 14 days.
JUnit records failures. Coverage JSON, XML and HTML show missing lines and
branches. Expected fixtures are [reviewed separately](../../tests/fixtures/README.md).

At the KF-004 baseline, 150 tests covered 797 of 845 statements and 250 of
304 branches on Python 3.12 with completion installed. Minimums are 94% and
82% respectively, checked before rounding. Most uncovered paths are in the
v0 parser, v0 compiler and SDF exporter.

Run lint, strict typing and security checks on Python 3.12.

```bash
python -m pip install -e . -r .github/quality.txt
pre-commit run --all-files --show-diff-on-failure
python -m mypy
radon cc kinforge -a -s
radon mi kinforge -s
python -m pip install bandit==1.9.4 pip-audit==2.10.1
bandit -r kinforge -ll
bash scripts/audit-dependencies.sh
```

Mypy checks the model, utilities, error classes and compiled representation
specified in pyproject.toml. Bandit checks production code. The dependency
audit resolves runtime and completion packages in a separate environment.

Check installed archives and the example CLI on Python 3.10 and 3.15.

```bash
python -m pip install build twine
bash scripts/check-distributions.sh
python -m pip install ".[completion]"
out=$(mktemp -d)
for input in examples/*.json; do
  kinforge build "$input" --out "$out/$(basename "$input" .json).sdf"
done
```

These are offline model compilation checks. They do not establish ROS,
libsdformat or Gazebo compatibility.

## Repository settings

Require the **Required checks** status from GitHub Actions on the default
branch. It checks the result of every matrix and job, including skipped and
cancelled jobs. Require PRs, resolved conversations and up-to-date branches.
Block force pushes and deletion. A self-review is a comment, so requiring
an approving review also requires another contributor.

[Release](release.yml) is separate. Pushing a version tag can publish packages
using the configured PyPI credentials. Never push a tag to test CI.
