# Contributing to Kinforge

## Start here

Use Python 3.10 or newer in a virtual environment. Run commands from the
repository root.

```bash
python -m pip install -e '.[test,completion]' -r .github/quality.txt
```

Start with one [roadmap issue](https://github.com/kinforge-dev/kinforge/issues/6).
Read its “Status at a53801f” section, check the findings against the current
checkout, and follow the numbered steps for your scope. Check “Depends on”
before starting and record any dependency that blocks the change. Keep one
issue per PR. Use `Closes #N` when the PR completes the issue or `Refs #N` for
a partial change. Record the checks run, intentional golden changes and
anything unverified in the [PR template](.github/PULL_REQUEST_TEMPLATE.md).
A change to `kinforge/` adds a [changelog fragment](changelog.d/README.md)
(`changelog.d/<number>.<type>.md`) instead of editing `CHANGELOG.md`.

## Where to work

| Location | Responsibility |
| --- | --- |
| [kinforge/parser](kinforge/parser) and [kinforge/schema](kinforge/schema) | Load versioned JSON, validate inputs, and report source locations. |
| [kinforge/compiler](kinforge/compiler) and [kinforge/model](kinforge/model) | Resolve assemblies and instances into a validated `CompiledModel` and compute kinematics. |
| [kinforge/exporters](kinforge/exporters) | Render SDF, URDF and state sidecars, then write artifacts. |
| [kinforge/review](kinforge/review) | Inspect compiled models and compare authored revisions. |
| [Lint framework issue #39](https://github.com/kinforge-dev/kinforge/issues/39) | Tracks the `kinforge/lint` layer for optional advisories over compiled models. |
| [tests](tests) and [docs](docs) | Regression coverage, fixture inputs, golden outputs and technical references. |

Use stable, deterministic ordering and serialization. Discuss new runtime
dependencies before adding them. Keep structured diagnostics consistent with
the [catalog](docs/diagnostics.md#codes): KF1xx for input, KF2xx for model
references, KF3xx for compilation and KF4xx for export.

## Verify changes

Start with the relevant focused test, such as
`python -m pytest tests/test_golden_sdf.py -q` for an SDF golden change.
Run the full checks before opening a PR.

```bash
python -m pytest tests -q --junitxml=reports/tests.xml \
  --cov=kinforge --cov-branch --cov-report=term-missing \
  --cov-report=json:reports/coverage.json --cov-report=xml:reports/coverage.xml \
  --cov-report=html:reports/html
python scripts/check_coverage.py reports/coverage.json
python -m mypy --cache-dir=/dev/null
pre-commit run --all-files --show-diff-on-failure
python -m unittest discover -s scripts
python scripts/check_links.py
git diff --exit-code -- tests/golden
test -z "$(git status --porcelain -- tests/golden)"
```

CI runs the core suite on Python 3.10 through 3.15. Coverage floors are
94% statements and 82% branches for the package, and 97% statements and
92% branches for the parser, compiler and model. The
[workflow guide](.github/workflows/README.md) also gives the package install,
example build and security checks that feed the required PR gate.

Never regenerate goldens in tests or CI. For an intentional output change,
build only the affected case in a temporary directory, review the diff,
explicitly replace the intended file and explain each changed value in the PR.
Review sidecars separately and follow the
[golden update procedure](tests/fixtures/README.md#deliberate-updates).
