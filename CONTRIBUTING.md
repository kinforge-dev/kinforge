# Contributing to Kinforge

Thank you for your interest in contributing to Kinforge! This document provides guidelines and instructions for contributing.

See the [repository contribution guide](AGENTS.md) for the issue workflow and required checks.

## Development Setup

### 1. Clone and Install

```bash
git clone https://github.com/kinforge-dev/kinforge.git
cd kinforge
python -m pip install -e ".[test]" -r .github/quality.txt
```

### 2. Install Pre-commit Hooks

```bash
pre-commit install
```

This will automatically run linters and formatters before each commit.

### 3. Verify distributions

On Linux or macOS with Python 3.10+, run these commands from the project root.
Each archive is installed with only its runtime dependencies in a fresh
environment outside the checkout. This check never publishes packages.

```bash
python -m pip install build twine
bash scripts/check-distributions.sh
```

To verify archives built elsewhere (the release candidate), set `DIST_DIR` to an absolute
path holding one wheel and one sdist; the script then builds nothing and writes
`SHA256SUMS`. See [docs/releasing.md](docs/releasing.md).

### 4. Check the documentation

```bash
python scripts/check_docs.py
```

This resolves links and anchors, rejects unclosed code fences and relative
links in the README (PyPI shows it outside the repository), and runs every
` ```bash runnable ` block in an empty directory with `kinforge` on `PATH`.
Mark a block runnable only when it is a complete session; end a command that is
expected to fail with `# exit status N`.

## Development Workflow

### 1. Create a Branch

```bash
git checkout -b feature/your-feature-name
# or
git checkout -b fix/your-bug-fix
```

### 2. Make Your Changes

- Write code following the existing style
- Add tests for new functionality
- Update documentation as needed
- Add a changelog fragment (step 3)

### 3. Add a changelog fragment

Do not edit `CHANGELOG.md`; every pull request doing so conflicts with the
next. Add one file `changelog.d/<number>.<type>.md` instead, where `<number>`
is the issue or pull request (or `+short-slug` when there is none) and
`<type>` is `added`, `changed`, `fixed`, `removed` or `security`:

```bash
printf '%s\n' '**`kinforge foo` command (#123):** what a user can now do.' \
  > changelog.d/123.added.md
python scripts/collect_changelog.py   # preview the entry
```

New pull requests use fragments. A pull request that changes `kinforge/` needs
a fragment, or a maintainer's `no changelog` label for a change users cannot
see. The check also accepts a direct edit of `CHANGELOG.md`, only so that
pull requests opened before fragments existed keep passing. Tests, documentation and CI
changes need neither. The details are in
[changelog.d/README.md](changelog.d/README.md); maintainers fold the fragments
into `CHANGELOG.md` at release with `python scripts/collect_changelog.py
--release X.Y.Z`.

### 4. Run Tests

```bash
# Run all tests
pytest tests/ -v

# Run with coverage
pytest tests/ --cov=kinforge --cov-report=term-missing

# Run specific test file
pytest tests/test_exporters.py -v
```

### 5. Run Pre-commit Checks

```bash
# Run all checks
pre-commit run --all-files

# Or let git hooks run automatically on commit
git commit -m "Your commit message"
```

### 6. Push and Create PR

```bash
git push origin feature/your-feature-name
```

Then create a Pull Request on GitHub.

## Code Standards

### Style Guide

We use:
- **black** for code formatting
- **isort** for import sorting
- **flake8** for linting
- **mypy** for strict type checking of the core model and utilities

Run the style checks with pre-commit and the type checks with `python -m mypy`.

### Testing

- All new features must include tests
- Maintain at least 94% statement and 82% branch coverage
- Test files should be named `test_*.py`
- Use descriptive test names and docstrings

Example:
```python
def test_export_sdf_with_namespace():
    """Test that namespaces are correctly applied in SDF export."""
    # Test implementation
```

### Commit Messages

Follow conventional commits:

```
feat: add support for URDF export
fix: correct joint limit validation
docs: update README with new examples
test: add tests for multi-model export
chore: update dependencies
```

### Documentation

- Add docstrings to all public functions/classes
- Update README.md if adding new features
- Add examples for new functionality
- Keep CONTRIBUTING.md up to date
- Record user-facing changes under `[Unreleased]` in [CHANGELOG.md](CHANGELOG.md)
- See the [component distribution design note](docs/component-distribution.md) for offline exchange, asset provenance, and registry criteria.

## Pull Request Process

1. **Before Submitting:**
   - All tests pass locally
   - Pre-commit hooks pass
   - Code coverage maintained or improved
   - Documentation updated

2. **PR Description Should Include:**
   - Summary of changes
   - Issue number (if applicable)
   - Testing performed
   - Screenshots (if UI changes)

3. **CI Checks:**
   Your PR will trigger automated checks:
   - Tests on Python 3.10 through 3.15
   - Linting and formatting
   - Security scans
   - Coverage reports

   All checks must pass before merge.

4. **Review Process:**
   - At least one approval required
   - Address reviewer feedback
   - Keep commits clean (squash if needed)

## Project Structure

```
kinforge/
├── kinforge/           # Main package
│   ├── compiler/       # Model compilation
│   ├── examples/       # Packaged copies of examples/ for `kinforge example`
│   ├── exporters/      # SDF, URDF exporters
│   ├── lint/           # Optional advisory rules over compiled models
│   ├── model/          # Core data models
│   ├── parser/         # JSON parsing
│   ├── review/         # Inspect and diff compiled models
│   ├── utils/          # Utilities
│   └── cli.py          # CLI interface
├── tests/              # Test suite
├── examples/           # Example models (kinforge/examples/ must stay identical)
├── scripts/            # Repository checks: links, docs, coverage, distributions
├── docs/               # Documentation
└── .github/            # GitHub Actions workflows
```

## Running CI Locally

See the [workflow guide](.github/workflows/README.md) for the exact test,
coverage, lint, type, package and security commands.
See the [project assessment](docs/assessment.md) for evidence status across roadmap claims.
See the [adoption study protocol](docs/adoption-study.md) for external workflow evaluation rules.

## Common Tasks

### Adding a New Exporter

1. Create `kinforge/exporters/your_format.py`
2. Implement export function
3. Add tests in `tests/test_your_format.py`
4. Update CLI to support new format
5. Add example usage

### Adding a Lint Rule

A lint rule is an optional advisory over a compiled model. It never changes
what compiles or exports. Rules live in `kinforge/lint/`; the
[diagnostic catalog](docs/diagnostics.md) lists the `KFL5xx` codes.

1. **Write the check as a generator of matches.** In `kinforge/lint/__init__.py`
   (simple structural checks) or `kinforge/lint/physical.py` (checks that
   measure mass or primitive geometry), add a function that takes a
   `CompiledModel` and yields `(kind, key, message)`, where `kind` is
   `bodies`, `joints` or `frames` and `key` is the compiled name such as
   `left/base`. State the measured value and the threshold in the message. If
   a check would need data that is absent (a mesh has no bounds), yield
   nothing instead of guessing.
2. **Register it.** Add a `_rule(code, severity, summary, fix, function)` entry
   to `RULES`, using the next free `KFL5nn` code and `"warning"` unless a
   finding is always wrong. A tunable threshold goes in the optional options
   mapping (see `physical.DENSITY_OPTIONS`); the function then takes a second
   argument holding the merged options. `_rule` fills in the source pointer
   into the authored file and, for a placed instance, the placement.
3. **Test the finding and its absence.** Add cases to `tests/test_lint.py` or
   `tests/test_lint_physical.py`: one model that triggers the rule with the
   exact message, one clean model, one edge at the threshold, and a model whose
   data the rule cannot measure. The shipped examples must stay free of
   findings (`test_shipped_examples_lint_clean`); if a rule would flag one,
   fix the rule or discuss changing the example first.
4. **Document it.** Add a row to the `KFL5xx` table in
   [docs/diagnostics.md](docs/diagnostics.md) and an entry to `CHANGELOG.md`.
   Users silence a finding with a scoped suppression that names a reason, so
   write the fix text for the common legitimate case.
5. **Run the checks** in [AGENTS.md](AGENTS.md#verify-changes) and
   `kinforge lint examples/*.json`.

### Changing a Notebook

Edit the `.ipynb` in JupyterLab, run it top to bottom, then commit it **without outputs**
(the `nbstripout` pre-commit hook does this). Check it with
`python -m pip install -e ".[notebooks]"` and `python scripts/run_notebooks.py notebooks/NAME.ipynb`.
See [notebooks/README.md](notebooks/README.md).

### Property Tests

`tests/test_properties.py` checks invariants on generated inputs with
[Hypothesis](https://hypothesis.readthedocs.io), a test-only dependency (the `test` extra).
`tests/strategies.py` builds plain JSON dicts: kinematic trees with mixed joint types, one
assembly placed several times, and documents broken in exactly one way. The oracles are
written in the test with lists and `math`, not with the code under test: a root count from
the dict, a 4x4 matrix product for forward kinematics, a link count from the assembly.

| Profile | Examples | When |
| --- | --- | --- |
| `pr` (default) | 50 per property, `derandomize=True` | every pull request and push |
| `scheduled` | 2000 per property, random seed | the weekly CI run (`HYPOTHESIS_PROFILE=scheduled`) |
| `dev` | 10 | a quick local run |

```bash
HYPOTHESIS_PROFILE=scheduled python -m pytest tests/test_properties.py   # the long run
```

The `pr` profile always runs the same examples, so a pull request failure reproduces on
your machine. A `scheduled` failure prints the shrunk input and a `@reproduce_failure(...)`
line: add that decorator, or run with `--hypothesis-seed=N` for the seed the run printed.
Then promote the shrunk input to an explicit `@example(...)` on the property (see the
back-edge test) or a fixture-based test, so the regression runs on every pull request
whatever the profile. The example database `.hypothesis/` is not committed.

To check that the generators can find a real fault, `test_skipping_the_cycle_check_is_found_and_shrunk`
disables `_validate_no_cycles`: a back edge is still refused (a tree without a root or with two
parents is caught elsewhere), but a ring of bodies detached from the tree is accepted, and
Hypothesis shrinks it to the smallest case, a two-body tree and a two-body ring
(`ring0 -[loop0]-> ring1 -[loop1]-> ring0`). Without the fault the same search finds nothing.

### Adding Tests

1. Create test file in `tests/`
2. Import required modules
3. Write test classes/functions
4. Run: `pytest tests/test_your_file.py -v`

### Updating Dependencies

1. Edit `pyproject.toml`
2. Run tests: `pytest tests/`
3. Update `.pre-commit-config.yaml` if needed
4. Test pre-commit: `pre-commit run --all-files`

## Getting Help

- 📖 Read the [Documentation](docs/)
- 💬 Ask questions in [Issues](https://github.com/kinforge-dev/kinforge/issues)
- 🐛 Report [Issues](https://github.com/kinforge-dev/kinforge/issues)

## Project files

- [Code of Conduct](CODE_OF_CONDUCT.md) covers community standards and reporting.
- [Citation metadata](CITATION.cff) provides the details for citing Kinforge.
- [Maintainer guide](MAINTAINING.md) covers triage, releases and fixture review.

## Code of Conduct

Be respectful, inclusive, and collaborative. We're all here to build something great together!

Report security vulnerabilities privately as described in [SECURITY.md](SECURITY.md), not in public issues.

## License

By contributing, you agree that your contributions will be licensed under the Apache License 2.0.
