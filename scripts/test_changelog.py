"""Exercise changelog fragment collection and the pull request check."""

import io
import shutil
import subprocess  # nosec B404
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import TestCase

from check_changelog_fragment import problems
from collect_changelog import fragment_problem, main, read_fragments

CHANGELOG = """# Changelog

Intro.

## [Unreleased]

### Added

- **Old added (#1):** already here.

### Fixed

- **Old fix (#2):** already here.

### Notes

- A custom heading.

## [1.0.0] - 2026-01-01

### Added

- First.
"""


class CollectTests(TestCase):
    """Fragment names, ordering and folding into a release."""

    def setUp(self) -> None:
        """Create a repository with a changelog and a fragments folder."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "changelog.d").mkdir()
        (self.root / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")

    def fragment(self, name: str, text: str) -> None:
        """Write one fragment."""
        (self.root / "changelog.d" / name).write_text(text, encoding="utf-8")

    def run_main(self, *args: str) -> tuple[int, str, str]:
        """Run the collector on the temporary repository."""
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--root", str(self.root), *args])
        return code, out.getvalue(), err.getvalue()

    def test_names(self) -> None:
        """Numbers and slugs pass; everything else says what is expected."""
        for good in ("47.added.md", "+faster-diff.changed.md", "9.security.md"):
            self.assertIsNone(fragment_problem(good), good)
        for bad in (
            "47.md",
            "x.added.md",
            "47.added.txt",
            "47.feature.md",
            "+Bad.fixed.md",
        ):
            self.assertIsNotNone(fragment_problem(bad), bad)
        self.assertIn("unknown type", fragment_problem("47.feature.md") or "")

    def test_order_is_numeric_then_slug_and_independent_of_creation(self) -> None:
        """#9 comes before #10; slugs follow, alphabetically."""
        for name in ("10.added.md", "+zeta.added.md", "9.added.md", "+alpha.added.md"):
            self.fragment(name, f"**{name}:** text")
        names = [n for n, _ in read_fragments(self.root / "changelog.d")["added"]]
        self.assertEqual(
            names, ["9.added.md", "10.added.md", "+alpha.added.md", "+zeta.added.md"]
        )

    def test_preview_changes_nothing(self) -> None:
        """Without ``--release`` the changelog and fragments are untouched."""
        self.fragment("5.fixed.md", "**Fix (#5):** done\nmore detail")
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(out, "### Fixed\n\n- **Fix (#5):** done\n  more detail\n")
        self.assertEqual((self.root / "CHANGELOG.md").read_text("utf-8"), CHANGELOG)
        self.assertTrue((self.root / "changelog.d/5.fixed.md").exists())

    def test_release_merges_existing_entries_and_fragments(self) -> None:
        """Old entries first, fragments after, types in Keep a Changelog order."""
        self.fragment("12.fixed.md", "**Fix (#12):** new")
        self.fragment("3.added.md", "**Add (#3):** new")
        self.fragment("+gone.removed.md", "- **Gone:** already a bullet")
        self.fragment("README.md", "not a fragment")
        code, out, err = self.run_main("--release", "1.1.0", "--date", "2027-01-31")
        self.assertEqual((code, err), (0, ""), out)
        text = (self.root / "CHANGELOG.md").read_text("utf-8")
        self.assertEqual(
            text,
            "# Changelog\n\nIntro.\n\n## [Unreleased]\n\n"
            "## [1.1.0] - 2027-01-31\n\n"
            "### Added\n\n- **Old added (#1):** already here.\n\n- **Add (#3):** new\n\n"
            "### Fixed\n\n- **Old fix (#2):** already here.\n\n- **Fix (#12):** new\n\n"
            "### Removed\n\n- **Gone:** already a bullet\n\n"
            "### Notes\n\n- A custom heading.\n\n"
            "## [1.0.0] - 2026-01-01\n\n### Added\n\n- First.\n",
        )
        self.assertEqual(
            [p.name for p in (self.root / "changelog.d").iterdir()], ["README.md"]
        )

    def test_release_is_deterministic(self) -> None:
        """Two runs on the same inputs write the same bytes."""
        results = []
        for _ in range(2):
            shutil.copy(self.root / "CHANGELOG.md", self.root / "backup.md")
            for name in ("2.added.md", "10.added.md", "+x.fixed.md"):
                self.fragment(name, f"**{name}:** t")
            self.run_main("--release", "2.0.0", "--date", "2027-02-02")
            results.append((self.root / "CHANGELOG.md").read_text("utf-8"))
            shutil.copy(self.root / "backup.md", self.root / "CHANGELOG.md")
        self.assertEqual(results[0], results[1])

    def test_bad_input_fails_without_writing(self) -> None:
        """A bad name, an empty file, a bad version and a missing section."""
        self.fragment("1.feature.md", "x")
        self.fragment("2.added.md", "  \n")
        code, _, err = self.run_main("--release", "1.1.0")
        self.assertEqual(code, 1)
        self.assertIn("1.feature.md: unknown type", err)
        self.assertIn("2.added.md: the fragment is empty", err)
        self.assertEqual((self.root / "CHANGELOG.md").read_text("utf-8"), CHANGELOG)
        (self.root / "changelog.d/1.feature.md").unlink()
        (self.root / "changelog.d/2.added.md").unlink()
        self.assertEqual(self.run_main("--release", "1.1")[0], 1)
        self.assertEqual(self.run_main("--release", "1.1.0")[0], 0)  # old entries only
        (self.root / "CHANGELOG.md").write_text("# Changelog\n", encoding="utf-8")
        self.assertIn("[Unreleased]", self.run_main("--release", "1.2.0")[2])

    def test_nothing_to_release_is_an_error(self) -> None:
        """An empty Unreleased section and no fragments is not a release."""
        (self.root / "CHANGELOG.md").write_text(
            "## [Unreleased]\n\n## [1.0.0] - x\n", encoding="utf-8"
        )
        code, _, err = self.run_main("--release", "1.0.1")
        self.assertEqual(code, 1)
        self.assertIn("Nothing to release", err)

    def test_the_repository_fragments_are_valid(self) -> None:
        """Every fragment checked into this repository parses."""
        repo = Path(__file__).resolve().parents[1]
        read_fragments(repo / "changelog.d")  # raises FragmentError on a bad one


class CheckTests(TestCase):
    """The pull request rule."""

    def test_package_change_needs_a_fragment(self) -> None:
        """A kinforge/ change without a fragment fails and says how to fix it."""
        (message,) = problems([("M", "kinforge/cli.py")], [])
        self.assertIn("changelog.d/<number>", message)
        self.assertIn("no changelog", message)

    def test_fragment_or_label_passes(self) -> None:
        """Either an added fragment or the label is enough."""
        self.assertEqual(
            problems([("M", "kinforge/cli.py"), ("A", "changelog.d/5.fixed.md")], []),
            [],
        )
        self.assertEqual(problems([("M", "kinforge/cli.py")], ["no changelog"]), [])

    def test_editing_changelog_md_directly_still_passes(self) -> None:
        """Pull requests opened before fragments keep working; new ones use fragments."""
        self.assertEqual(
            problems([("M", "kinforge/cli.py"), ("M", "CHANGELOG.md")], []), []
        )

    def test_only_package_changes_need_one(self) -> None:
        """Tests, docs and CI do not."""
        changes = [
            ("M", "tests/test_x.py"),
            ("M", "docs/a.md"),
            ("M", ".github/workflows/ci.yml"),
        ]
        self.assertEqual(problems(changes, []), [])

    def test_editing_an_old_fragment_or_the_readme_does_not_count(self) -> None:
        """Only an added fragment satisfies the rule."""
        for change in (("M", "changelog.d/5.fixed.md"), ("A", "changelog.d/README.md")):
            self.assertEqual(len(problems([("M", "kinforge/a.py"), change], [])), 1)

    def test_a_misnamed_added_fragment_fails_even_with_the_label(self) -> None:
        """A typo is reported before release."""
        (message,) = problems([("A", "changelog.d/oops.md")], ["no changelog"])
        self.assertIn("oops.md", message)

    def test_runs_against_a_real_git_history(self) -> None:
        """The script reads ``git diff BASE...HEAD`` and sets the exit status."""
        script = Path(__file__).with_name("check_changelog_fragment.py")
        with tempfile.TemporaryDirectory() as tmp:

            def git(*args: str) -> None:
                subprocess.run(  # nosec B603 B607
                    [
                        "git",
                        "-c",
                        "user.name=t",
                        "-c",
                        "user.email=t@example.org",
                        *args,
                    ],
                    cwd=tmp,
                    check=True,
                    capture_output=True,
                )

            git("init", "-q", "-b", "base")
            (Path(tmp) / "kinforge").mkdir()
            (Path(tmp) / "kinforge/a.py").write_text("x = 1\n")
            git("add", "-A")
            git("commit", "-qm", "base")
            git("checkout", "-qb", "topic")
            (Path(tmp) / "kinforge/a.py").write_text("x = 2\n")
            git("commit", "-qam", "change")

            def run(*extra: str) -> int:
                return subprocess.run(  # nosec B603
                    [sys.executable, str(script), "base", *extra],
                    cwd=tmp,
                    capture_output=True,
                    text=True,
                ).returncode

            self.assertEqual(run(), 1)
            self.assertEqual(run("--labels-json", '["no changelog"]'), 0)
            (Path(tmp) / "changelog.d").mkdir()
            (Path(tmp) / "changelog.d/7.fixed.md").write_text("**Fix:** x\n")
            git("add", "-A")
            git("commit", "-qm", "fragment")
            self.assertEqual(run(), 0)
