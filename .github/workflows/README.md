# Kinforge checks

[CI](ci.yml) runs on pull requests and pushes to main or master, and every
Monday at 06:00 UTC with freshly resolved dependencies. Jobs use read-only
repository access, no saved checkout credentials and no publishing secrets.
New pushes cancel obsolete PR checks. The matrix keeps running after failures.

The `changelog` job in [CI](ci.yml) is part of the required checks and runs on
pull requests only; adding or removing the `no changelog` label re-runs the
workflow. It fails a pull request that changes `kinforge/` without adding a
`changelog.d/` fragment, editing `CHANGELOG.md` directly (accepted for pull
requests opened before fragments) or carrying the `no changelog` label, and it
fails any added fragment with a bad name. Run it locally with
`python scripts/check_changelog_fragment.py origin/master`.

The `Scaling benchmark` workflow (`scaling.yml`, separate from `ci.yml` so that a dispatch runs only it) runs `benchmarks/run.py` and `benchmarks/plot.py`
(see [docs/performance.md](../../docs/performance.md#scaling-harness)) on a manual
`workflow_dispatch` (family, sizes, repeat and seed are inputs) and on the weekly
schedule, never on pull requests. It uploads `results.jsonl`, the summary and
two charts as one artifact, and it is advisory: it is not in the required checks
and enforces no time budget. A run past its timeout or memory ceiling is recorded
as censored, with the limit.

The `Conformance report` job merges the results of the `Gazebo smoke` and
`URDF cross-check (advisory)` jobs into the run summary, using
`scripts/conformance_report.py`. It is advisory and not in the required checks:
it depends on external tools, so their failures should not block unrelated
changes, and a target without results is shown as untested, never as passed.
The core suite's drift test (`tests/test_conformance_report.py`) is what guards
`docs/conformance.md` against regressions. See
[docs/conformance.md](../../docs/conformance.md).

The `Notebooks` job executes every notebook in `notebooks/` with
`python scripts/run_notebooks.py` after `pip install -e ".[notebooks]"`. It is
part of the required checks: a notebook error is a user-facing break, and the
merge queue merges changes that were each green alone (two pull requests that
passed separately once broke notebook 2 together). Notebooks 01 and 03 need no
network. Notebook 02 downloads Universal Robots' description from GitHub and is
reported as skipped, with the job still passing, when the download is
unavailable, unless `KINFORGE_REQUIRE_NETWORK=1`. Notebooks are committed
without outputs (the `nbstripout` pre-commit hook, and a test).

The `Release rehearsal` workflow is a dry run of a release: it builds the wheel and the
sdist twice and compares them, checks the metadata, contents and changelog fragments with
`scripts/check_release.py`, records `SHA256SUMS`, keeps the archives as a release
candidate, and installs those exact files on Python 3.10 and 3.15. It runs on
`workflow_dispatch` (with an optional tag to check) and on pull requests that touch the
version, the changelog or the packaging files. It has read-only access, no secrets and no
environment, creates no tag and uploads nowhere; it is advisory. See
[docs/releasing.md](../../docs/releasing.md).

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

At the KF-004 baseline, 150 tests covered 803 of 851 statements and 252 of
306 branches on Python 3.12 with completion installed. Minimums are 94% and
82% respectively, checked before rounding. Most uncovered paths are in the
v0 parser, v0 compiler and SDF exporter.

### Current CI baseline

The KF-004 figures above are a historical record. The release report
(`scripts/release_report.py`, described below) measures the current state; this
table is its output for one run, copied as it was produced and not edited. It is a
snapshot, not a target: run 49195334595 on `master` at `c49da21`, 2026-12-14.

| Python | Tests | Failed | Skipped | Statements | Branches |
| --- | ---: | ---: | ---: | ---: | ---: |
| 3.10 | 1971 | 0 | 12 | 7403/7705 (96.08%) | 2454/2674 (91.77%) |
| 3.11 to 3.13 | 1971 | 0 | 11 | 7403/7705 (96.08%) | 2454/2674 (91.77%) |
| 3.14 and 3.15 | 1971 | 0 | 11 | 7238/7542 (95.97%) | 2453/2674 (91.74%) |

| Scope | Metric | Lowest over the matrix | Floor (enforced) | Target (proposed) |
| --- | --- | ---: | ---: | ---: |
| Whole package | statements | 95.97% (3.14) | 94% | 90% |
| Whole package | branches | 91.74% (3.14) | 82% | 90% |
| Core | statements | 98.06% (3.14) | 97% | 95% |
| Core | branches | 95.45% (3.10) | 92% | 95% |

Core is `compiler`, `model` and `parser`. The targets (95% core, 90% overall,
applied to statements and to branches alike) are proposals from issue #63; they are
not enforced, and the floors are the gate. Floors are never raised above the lowest
measured value of the matrix, so a floor change is a deliberate, reviewed step. The
3.14 and 3.15 rows differ because some code paths exist only on older interpreters.
Strict typing of the whole package (`python -m mypy --strict kinforge`) is advisory:
measured on macOS with Python 3.12 it reports 39 errors in 4 files (`cli.py` and the
exporters are outside the strict set). The type-check and metric rows come from the `quality-reports` artifact, which no run
has produced yet, so a report of that run is `INCOMPLETE`; the simulator, conformance and
benchmark rows show `missing` until their jobs publish files.

### Release quality report

The `Release quality report` job (advisory, not in the required checks) runs after the
test, quality and simulator jobs, downloads what they uploaded and runs
`scripts/release_report.py`. It writes `release-report.md` (also in the run summary) and
`release-report.json`. Each row is `PASS`, `FAIL` or `missing`; the verdict is `FAIL` when
any measured row fails (a failed or errored test, a coverage floor not met on any Python
version, a failing strict type check of the enforced set, a failed conformance case)
whatever the coverage says, `INCOMPLETE` when nothing failed but the tests or coverage of a
Python in the matrix, or the enforced strict-typing result, are missing, and `PASS`
otherwise. The expected Pythons are read from the `test` job's matrix in `ci.yml`. A job that did not run or upload
shows as `missing`; it is never filled in from another run. The quality job uploads
`mypy-core.txt`, `mypy-whole.txt` (the advisory whole-package run, which never fails the
job) and `metrics.txt` (radon and line counts) as the `quality-reports` artifact.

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

Mypy checks the model, utilities, error classes, compiler and parser
specified in pyproject.toml. Bandit checks production code. The dependency
audit resolves runtime and completion packages in a separate environment.

Check installed archives and the example CLI on Python 3.10 and 3.15.

```bash
python -m pip install build twine
bash scripts/check-distributions.sh
python -m pip install ".[completion]"
out=$(mktemp -d)
for input in examples/*.json examples/*/*.json; do
  case "$input" in *.tests.json | *.component.json) continue ;; esac
  kinforge build "$input" --out "$out/$(basename "$(dirname "$input")")_$(basename "$input" .json).sdf"
done
kinforge test examples/palletizing_cell/cell.tests.json examples/palletizing_cell/cell_fixed.tests.json
kinforge test examples/palletizing_cell/cell_bad.tests.json   # exits 5: the deliberate regression
```

These are offline model compilation checks. They do not establish ROS,
libsdformat or Gazebo compatibility.

## Model review

The advisory `model-review` job runs on pull requests only. It installs the
*base* branch (never the pull request), then compares every changed model file
between the merge base and the pull request head, as data, and writes a summary
to the job summary and `summary.md`, `review.json` and `junit.xml` to an
artifact. It uses a read-only token and posts no comments. A change to a valid
model is information; an invalid model, a shallow or missing history, or a
failing test that names a changed model fails the job. A pull request that adds
the job itself finds no tool on its base branch and reports that.

Replay it locally from a full clone:

```bash
python scripts/model_review.py origin/master HEAD out/
python scripts/model_review.py origin/master HEAD out/ --tests-junit reports/tests.xml
```

The job also prints the summary in its log (a `Model review summary` group), so a failure is readable without downloading the artifact. A model file that uses features the pull request itself adds is shown as "Not reviewed" and does not fail the job.

## Repository settings

The [default branch ruleset](../rulesets/default-branch.json) is an admin
configuration template. Committing the file does not activate it. The
`~DEFAULT_BRANCH` selector follows a rename. The rules block deletion and
force pushes, require a PR and resolved conversations, require **Required
checks** from GitHub Actions, and merge through GitHub's merge queue (squash,
up to five entries built together). The queue tests each pull request on top
of `master` and the entries ahead of it, so a branch need not be updated by
hand before merging; CI runs on `merge_group` events for that. No actors bypass the
rules. The approval count is zero to support maintainer self-review.
A self-review comment does not count as an independent approval.

To apply once, a repository admin can import the JSON under Settings →
Rules → Rulesets, or run the first command below from the repository root.
Check for an existing ruleset first. Use the second command to verify the
effective rules on the current default branch.

```bash
gh api -X POST repos/kinforge-dev/kinforge/rulesets --input .github/rulesets/default-branch.json
gh api "repos/kinforge-dev/kinforge/rules/branches/$(gh api repos/kinforge-dev/kinforge --jq .default_branch)"
```

To rename the default branch from `main` to `master`, use the repository
Branches page or the following admin command. GitHub retargets open pull
requests. Both names are included in CI and Post-Merge.

```bash
gh api -X POST repos/kinforge-dev/kinforge/branches/main/rename -f new_name=master
```

[Release](release.yml) is separate. Pushing a version tag publishes packages: a guard
checks the tag, its branch and the required checks, one candidate is built and
checked, and the `pypi` environment uploads those same files through trusted publishing
(no token, `id-token: write` only). See [docs/releasing.md](../../docs/releasing.md#what-a-tag-push-does).
Never push a tag to test CI.

The [release tag ruleset](../rulesets/release-tags.json) limits creating, updating and
deleting `refs/tags/v*` to repository admins. Apply it next to the branch ruleset, after
checking for an existing one:

```bash
gh api -X POST repos/kinforge-dev/kinforge/rulesets --input .github/rulesets/release-tags.json
```

## Patch versions after merge

[Post-Merge](post-merge.yml) runs after successful push CI on the default
branch. It checks that the tested commit is still the branch tip and belongs
to a merged PR. When that PR left the project version unchanged, it proposes
the next patch in `pyproject.toml` on `automation/version-X.Y.Z`. Multiple
merges while the same proposal is open share one bump. A manual version
change or the bump PR itself ends the cycle.

The version PR needs normal review and passing CI. The workflow never
pushes to the default branch, creates a tag or publishes a package. Only
the job that writes the proposal gets write permissions. It runs no code
from the checkout. Test the version logic with
`python -m unittest discover -s scripts` on Python 3.12.

GitHub must allow Actions to create PRs under Settings → Actions → General.
If the organization restricts this, use the comparison link in the job
summary to open the generated branch as a PR. Approve the CI run if GitHub
holds it for review. Rerunning the job will reuse an existing proposal.
