# GitHub Actions Workflows

This directory contains GitHub Actions workflows for CI/CD automation.

## Workflows

### 1. **CI (`ci.yml`)**
**Triggers:** Pull requests and pushes to main/master

**Jobs:**
- **Test**: Runs pytest on Python 3.9, 3.10, 3.11, 3.12
  - Executes full test suite
  - Generates coverage report
  - Uploads to Codecov (Python 3.11 only)

- **Lint**: Runs pre-commit hooks
  - black (code formatting)
  - isort (import sorting)
  - flake8 (linting)
  - bandit (security)
  - autoflake (unused imports)

- **Build**: Builds the package
  - Creates wheel and sdist
  - Validates with twine

- **Integration**: Tests CLI and examples
  - Verifies all example files can be exported
  - Tests kinforge CLI commands

### 2. **Coverage (`coverage.yml`)**
**Triggers:** Pull requests and pushes to main/master

**Jobs:**
- Generates comprehensive coverage reports
- Creates HTML, XML, and JSON coverage reports
- Posts coverage comment on PRs
- Uploads to Codecov
- Minimum coverage thresholds:
  - Green: 75%
  - Orange: 60%

### 3. **Security (`security.yml`)**
**Triggers:** Pull requests, pushes to main/master, weekly schedule

**Jobs:**
- **Bandit**: Security vulnerability scanning
- **Dependency Review**: Checks dependency changes in PRs
- **Safety**: Checks for known security vulnerabilities in dependencies

### 4. **Code Quality (`code-quality.yml`)**
**Triggers:** Pull requests and pushes to main/master

**Jobs:**
- **Type Check**: Runs mypy for type checking
- **Complexity**: Analyzes code complexity with radon
  - Cyclomatic complexity
  - Maintainability index
- **Line Count**: Reports code metrics
- **Documentation**: Checks docstrings with pydocstyle

### 5. **Release (`release.yml`)**
**Triggers:** Version tags (v*.*.*)

**Jobs:**
- Runs full test suite before release
- Builds package
- Publishes to Test PyPI (optional)
- Publishes to PyPI
- Creates GitHub release with artifacts

## Setup Requirements

### Secrets
Add these secrets in GitHub repository settings:

- `PYPI_API_TOKEN`: PyPI API token for publishing
- `TEST_PYPI_API_TOKEN`: Test PyPI API token (optional)
- `CODECOV_TOKEN`: Codecov token (optional, for private repos)

### Branch Protection
Recommended settings for main/master:
- Require status checks to pass before merging
- Required checks:
  - `Test Python 3.11`
  - `Lint and Format Check`
  - `Build Package`
  - `Integration Tests`
- Require branches to be up to date

## Local Testing

Run the same checks locally before pushing:

```bash
# Run tests
pytest tests/ --cov=kinforge --cov-report=term-missing -v

# Run pre-commit
pre-commit run --all-files

# Build package
python -m build

# Test CLI
kinforge build examples/simple_arm.json --out /tmp/test.sdf
```

## Workflow Status Badges

Add these to your README.md:

```markdown
![CI](https://github.com/kinforge-dev/kinforge/workflows/CI/badge.svg)
![Coverage](https://codecov.io/gh/kinforge-dev/kinforge/branch/main/graph/badge.svg)
![Security](https://github.com/kinforge-dev/kinforge/workflows/Security/badge.svg)
```
