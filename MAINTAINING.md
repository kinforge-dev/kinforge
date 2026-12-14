# Maintaining Kinforge

## Triage issues and review changes

Review new [issues](https://github.com/kinforge-dev/kinforge/issues) and ask
for a Kinforge version, Python version, minimal input, exact command, and
expected and actual results when they are missing. Track planned work and
dependencies in [roadmap issue #6](https://github.com/kinforge-dev/kinforge/issues/6).
Check each issue's recorded status against the current checkout before assigning
work. Keep a PR scoped to one issue and record checks, fixture changes and
unverified items using the [PR template](.github/PULL_REQUEST_TEMPLATE.md).

Route security reports through the [security policy](SECURITY.md) and
conduct reports through the [Code of Conduct](CODE_OF_CONDUCT.md).

## Review weekly dependency updates

[Dependabot](.github/dependabot.yml) checks the repository root weekly and
groups updates by ecosystem.

| Group | Ecosystem | Review |
| --- | --- | --- |
| `actions` | GitHub Actions | Review workflow changes, SHA pins and release notes for changes to action inputs. |
| `pre-commit` | Pre-commit hooks | Run the updated hooks and review any changes they make. |
| `python` | pip dependencies | Review dependency bounds and check the supported Python matrix and package checks. |

Review each grouped PR and require passing CI before merging. The
[workflow guide](.github/workflows/README.md) lists the checks and local commands.

## Review the post-merge patch proposal

[Post-Merge](.github/workflows/post-merge.yml) runs after successful push CI on
the default branch. It checks that the tested commit is still the branch tip
and corresponds to a merged PR. If the merge left the version unchanged,
it proposes the next patch in `pyproject.toml` on `automation/version-X.Y.Z`.
Multiple merges can share an open proposal. Review the proposal through the
normal PR and CI process. If GitHub restricts automated PR creation, use the
comparison link in the run summary. See the workflow guide for details on
[patch versions after merge](.github/workflows/README.md#patch-versions-after-merge).

## Prepare and publish a release

1. Record notable changes under `[Unreleased]` in the
   [changelog](CHANGELOG.md#unreleased) as they land. During release
   preparation, move the entries shipping in that release into the dated
   version section and retain `[Unreleased]` for subsequent work.
2. Choose the reviewed release commit after CI passes. Check the version in
   [pyproject.toml](pyproject.toml) and keep [CITATION.cff](CITATION.cff) in
   sync during release preparation.
3. Push a release tag only when ready to publish. The tag must be `v` plus
   the exact version in that commit's `pyproject.toml`. **Never push a tag to
   test CI.**
4. Follow the [release workflow](.github/workflows/release.yml). The Python
   3.10–3.15 test matrix gates publishing. The wheel and source archive are
   built once, checked with strict Twine validation, and installed in fresh
   environments. The publishing job uses the `pypi` environment and sends
   the checked archives to TestPyPI before PyPI. After publishing succeeds,
   verify the GitHub release has those same files.

Before tagging, rehearse the release: [docs/releasing.md](docs/releasing.md) has the
checklist, the commands, what each check proves, the maintainer-only settings and
how to roll back a defective release. The `Release rehearsal` workflow does it on
GitHub without publishing.

## Update golden files deliberately

Use the [fixture update procedure](tests/fixtures/README.md#deliberate-updates).
Build only the affected case in a temporary directory, inspect the diff, then
replace each intended fixture explicitly. Review sidecar changes separately,
run the golden tests and explain each changed value in the PR. Never refresh
expected files from tests or CI.
