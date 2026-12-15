# Releasing Kinforge

A release is a version in `pyproject.toml`, a dated section in the changelog, one wheel and
one sdist built from the same commit, and a tag. Everything up to the tag can be rehearsed
without publishing anything: the rehearsal below uses no secrets, no environment and
read-only access, creates no tag and uploads nothing to any package index. **Never push a
tag to test anything.**

## The rehearsal

Run it from a clean checkout of the commit you mean to release. Locally:

```bash
python -m pip install build twine
export SOURCE_DATE_EPOCH="$(git log -1 --format=%ct)"
for n in a b; do                       # each build from its own copy of the commit: nothing leftover
  mkdir "src-$n" && git archive HEAD | tar -x -C "src-$n"
  (cd "src-$n" && python -m build --sdist --wheel --outdir "$OLDPWD/dist-$n")
done
python scripts/check_release.py compare dist-a dist-b      # two builds agree
python -m twine check --strict dist-a/*
python scripts/check_release.py sums dist-a                # writes dist-a/SHA256SUMS
python scripts/check_release.py check dist-a --rehearse --require-sums --tag vX.Y.Z
DIST_DIR="$PWD/dist-a" bash scripts/check-distributions.sh # installs each archive, runs the workflow
```

On GitHub the same steps are the **Release rehearsal** workflow
(`.github/workflows/release-rehearsal.yml`): start it from the Actions tab with the tag you
plan to use (or leave it empty), and it also runs on pull requests that change
`pyproject.toml`, `MANIFEST.in`, `CHANGELOG.md`, the checker or the rehearsal itself (not on
every pull request: almost all of them add a changelog fragment). A pull request run builds
GitHub's merge of the branch into the base, so its candidate is a rehearsal and **must not be
published**; run it from the release commit on the default branch. It builds twice, compares, checks, records the checksums in the run
summary, keeps `dist/` and `SHA256SUMS` for 14 days as the **release candidate**, and then
installs those exact files on Python 3.10 and 3.15 in clean environments and runs the
documented offline review workflow. It is advisory: it is not one of the required checks.

### What each step proves

| Step | Proves | Fails when |
| --- | --- | --- |
| `compare` | the wheels are byte for byte equal and the sdists hold the same files with the same modes, sizes and contents | a build leaves something behind or is not deterministic. Both builds run on one machine seconds apart with a fixed `SOURCE_DATE_EPOCH`, so this does not test dependence on the clock or on the machine, and the wheel bytes also depend on the version of `build` and `setuptools` (the workflow summary prints them) |
| `twine check --strict` | the metadata is valid and the description renders | the long description or a field is malformed |
| `check` | the tag is `v` plus `project.version`; wheel and sdist name that version, the project, the licence expression and `Requires-Python` of `pyproject.toml`; a summary, a Markdown description, a `Homepage` URL, no `TODO` or `UNKNOWN`; no relative link in the description; the schemas, demo, examples, licence files and entry point are in the wheel and no tests or bytecode; the sources, `examples/`, fixtures and goldens are in the sdist and no VCS or cache folders | any of those is wrong |
| `check` (changelog) | for a **release** (without `--rehearse`): `CHANGELOG.md` has a `## [X.Y.Z] - YYYY-MM-DD` heading and `changelog.d/` holds only its README. In a **rehearsal**: the fragments fold cleanly into that section (in a temporary copy; nothing is written) | a fragment is misnamed or empty, the heading is missing at release time, or a fragment was left behind |
| `sums`, `check --require-sums` and `sha256sum -c` | the files that are installed are the files that were checked; `--require-sums` makes a missing checksum file a failure, as a release must | a byte changed between steps, or the file is missing |
| `check-distributions.sh` | each archive installs into a clean environment, `pip check` passes, the bundled schemas and licence are present, the quick start and the offline review workflow run from the install, and the schema compatibility test passes | an install or a documented command breaks |

### Reproducibility, exactly

With `SOURCE_DATE_EPOCH` set to the commit time, two builds of the same commit give
**byte-identical wheels**. The two **sdists contain identical files** (same names, modes,
sizes and contents) but are not byte-identical: setuptools writes the build time into the tar
member times and the gzip header whatever `SOURCE_DATE_EPOCH` says. `compare` therefore
compares sdists member by member and prints a note that the archive bytes differ. The
checksum recorded in `SHA256SUMS` belongs to the one candidate that was kept; publish that
file, never a rebuild.

## Checklist

1. `main` is green, including **Required checks**, on the commit you will release.
2. The version in `pyproject.toml` and `CITATION.cff` is the one you mean to ship
   (post-merge automation proposes patch bumps; see the [workflow guide](../.github/workflows/README.md#patch-versions-after-merge)).
3. Fold the changelog: `python scripts/collect_changelog.py --release X.Y.Z --date YYYY-MM-DD`,
   review the diff and merge it through a pull request.
4. Run the rehearsal on the merged commit and read the summary. Without `--rehearse`
   (`check dist-a --tag vX.Y.Z --require-sums`) the changelog check is the strict one and must pass.
5. Review the candidate's contents list in the run, and compare the versions in the compatibility
   table of [docs/baseline-1.1.1.md](baseline-1.1.1.md) with what you are shipping.
6. A maintainer other than the author approves the release.
7. Tag the commit `vX.Y.Z` (the tag must equal `v` plus the version) and let the
   [release workflow](../.github/workflows/release.yml) publish, then check that the GitHub
   release and the package index hold the same files as `SHA256SUMS`.

## What only maintainers can do

These are settings outside the repository, and nothing in the repository changes them:

- register this repository, the workflow file `release.yml` and the environment `pypi` as a
  **trusted publisher** on PyPI, and then delete the secrets `PYPI_API_TOKEN` and
  `TEST_PYPI_API_TOKEN` and revoke the tokens on PyPI and TestPyPI;
- add required reviewers to the `pypi` environment, and restrict it to `v*` tags;
- apply the [release tag ruleset](../.github/rulesets/release-tags.json), which limits
  creating, updating and deleting `refs/tags/v*` to repository admins (bypass role 5), beside
  the [default-branch ruleset](../.github/rulesets/default-branch.json):
  `gh api -X POST repos/kinforge-dev/kinforge/rulesets --input .github/rulesets/release-tags.json`
  (check for an existing ruleset first, and change the bypass role if maintainers are not admins);

### What a tag push does

[`release.yml`](../.github/workflows/release.yml) runs only on a `vX.Y.Z` tag, with no
permission by default and every action pinned to a commit. It was written to be reviewed,
not run. Its jobs, in order:

1. **guard**: the tag is `v` plus `project.version` (`scripts/check_release.py tag`), the
   tagged commit is reachable from the default branch, and the **Required checks** job
   succeeded on that commit. A tag made before CI finished fails here; re-run the job.
2. **build**: builds the wheel and the sdist twice from copies of the tagged commit, compares
   them, runs `twine check --strict`, writes `SHA256SUMS` and runs
   `check_release.py check --require-sums --tag` (the strict changelog check: the section is
   dated and `changelog.d/` is empty). It uploads that one candidate.
3. **install**: installs those exact files on Python 3.10 and 3.15 in clean environments and
   runs the documented workflow (`check-distributions.sh` with `DIST_DIR`).
4. **publish**: in the protected `pypi` environment with only `id-token: write`. It
   downloads the candidate, runs `sha256sum -c SHA256SUMS` and uploads the same files with
   `pypa/gh-action-pypi-publish` through trusted publishing. It has no checkout, no build
   step and no secret.
5. **github-release**: with only `contents: write`, verifies the sums again and runs
   `gh release create --verify-tag` with the archives and `SHA256SUMS`.

The tests of every Python are not run again: the guard requires the green **Required checks**
of the tagged commit. The old TestPyPI step is gone (it ignored its own failure); the
rehearsal installs the exact candidate instead. If you want TestPyPI back, give it its own
trusted publisher and environment and make it a job `publish` needs.

**Until the maintainer steps above are done, a tag push fails at `publish` and nothing is
uploaded.** That is deliberate: the workflow no longer holds a token, so it cannot publish
without the trusted publisher. `scripts/test_release_workflow.py` pins the shape (no
secrets, per-job permissions, pins, the job chain) and `actionlint` accepts the file; neither
has run a release.

## Rolling back a defective release

PyPI never lets a file be replaced or a version reused, so a release cannot be undone, only
superseded:

1. **Yank** the version on PyPI (a maintainer action; the file stays installable by an exact
   pin but is no longer chosen by default), with a reason.
2. Fix the defect on `main` with a test that fails without the fix.
3. Release the next patch version through the checklist above, naming the yanked version and
   the defect in its changelog entry.
4. Edit the GitHub release of the bad version to say it is withdrawn and link the fix.
