"""Check the security shape of release.yml and the tag ruleset without running them."""

import json
import re
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
RULESET = ROOT / ".github" / "rulesets" / "release-tags.json"


def jobs(text: str) -> dict[str, str]:
    """Job name to its text, found by indentation (the file is plain block YAML)."""
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"(?m)^  ([a-z][a-z-]*):\n", body)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def permissions(job: str) -> dict[str, str]:
    block = re.search(r"(?m)^    permissions:\n((?:      .+\n)+)", job)
    if block is None:
        return {}
    pairs = (line.strip().split(": ") for line in block[1].splitlines())
    return dict(pairs)


def needs(job: str) -> set[str]:
    found = re.search(r"(?m)^    needs: (.+)$", job)
    return set(re.findall(r"[a-z-]+", found[1])) if found else set()


class WorkflowTests(TestCase):
    """The hardened workflow."""

    def setUp(self) -> None:
        self.jobs = jobs(WORKFLOW)

    def test_it_runs_on_version_tags_only(self) -> None:
        on = WORKFLOW.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
        self.assertEqual(re.findall(r"(?m)^  ([a-z_]+):", on), ["push"])
        self.assertIn('- "v*.*.*"', on)

    def test_nothing_is_granted_at_the_top(self) -> None:
        self.assertRegex(WORKFLOW, r"(?m)^permissions: \{\}$")

    def test_every_action_is_pinned_to_a_commit(self) -> None:
        uses = re.findall(r"(?m)^\s+(?:- )?uses: (\S+)", WORKFLOW)
        self.assertTrue(uses)
        for ref in uses:
            self.assertRegex(ref, r"@[0-9a-f]{40}$", ref)

    def test_every_checkout_drops_its_credentials(self) -> None:
        for name, job in self.jobs.items():
            for step in re.split(r"(?m)^      - ", job)[1:]:
                if step.startswith("uses: actions/checkout@"):
                    self.assertIn("persist-credentials: false", step, name)

    def test_there_is_no_secret_no_token_upload_no_third_party_release_action(
        self,
    ) -> None:
        for needle in ("secrets.", "|| true", "twine upload", "softprops", "API_TOKEN"):
            self.assertNotIn(needle, WORKFLOW, needle)

    def test_the_jobs_form_one_chain(self) -> None:
        self.assertEqual(
            set(self.jobs), {"guard", "build", "install", "publish", "github-release"}
        )
        self.assertEqual(needs(self.jobs["guard"]), set())
        self.assertEqual(needs(self.jobs["build"]), {"guard"})
        self.assertEqual(needs(self.jobs["install"]), {"build"})
        self.assertEqual(needs(self.jobs["publish"]), {"guard", "build", "install"})
        self.assertEqual(needs(self.jobs["github-release"]), {"publish"})

    def test_each_job_has_only_the_permissions_it_needs(self) -> None:
        want = {
            "guard": {"contents": "read", "checks": "read"},
            "build": {"contents": "read"},
            "install": {"contents": "read"},
            "publish": {"id-token": "write"},
            "github-release": {"contents": "write"},
        }
        for name, expected in want.items():
            self.assertEqual(permissions(self.jobs[name]), expected, name)

    def test_the_guard_checks_tag_branch_and_required_checks(self) -> None:
        guard = self.jobs["guard"]
        self.assertIn('check_release.py tag "$GITHUB_REF_NAME"', guard)
        self.assertIn("fetch-depth: 0", guard)
        self.assertIn('merge-base --is-ancestor "$GITHUB_SHA"', guard)
        self.assertIn("check_name=Required%20checks", guard)
        self.assertIn("test -n", guard)

    def test_publish_uploads_the_checked_files_and_builds_nothing(self) -> None:
        publish = self.jobs["publish"]
        self.assertRegex(publish, r"(?m)^    environment:\n      name: pypi$")
        self.assertIn("sha256sum -c SHA256SUMS", publish)
        self.assertIn("pypa/gh-action-pypi-publish@", publish)
        for needle in (
            "actions/checkout",
            "pip install",
            "python -m build",
            "twine",
            "setup-python",
            "password",
        ):
            self.assertNotIn(needle, publish, needle)

    def test_the_release_attaches_the_same_files_with_gh(self) -> None:
        release = self.jobs["github-release"]
        self.assertIn("sha256sum -c SHA256SUMS", release)
        self.assertIn("gh release create", release)
        self.assertIn("--verify-tag", release)
        self.assertIn("candidate/*", release)

    def test_the_build_checks_the_candidate_strictly_once_uploaded(self) -> None:
        build = self.jobs["build"]
        self.assertIn("check_release.py compare dist-a dist-b", build)
        self.assertIn("twine check --strict", build)
        self.assertIn('--tag "$GITHUB_REF_NAME" --require-sums', build)
        self.assertNotIn("--rehearse", build)
        self.assertIn("path: dist-a/", build)


class RulesetTests(TestCase):
    """The tag ruleset a maintainer applies."""

    def test_only_maintainers_can_create_move_or_delete_release_tags(self) -> None:
        data = json.loads(RULESET.read_text(encoding="utf-8"))
        self.assertEqual((data["target"], data["enforcement"]), ("tag", "active"))
        self.assertEqual(data["conditions"]["ref_name"]["include"], ["refs/tags/v*"])
        self.assertEqual(
            sorted(rule["type"] for rule in data["rules"]),
            ["creation", "deletion", "update"],
        )
        self.assertEqual(
            data["bypass_actors"],
            [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}],
        )
