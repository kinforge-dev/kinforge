"""Exercise the documentation checker with temporary repositories."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from check_docs import failing_runnable_blocks, relative_readme_links, unclosed_fences


class DocsTests(TestCase):
    """Fenced blocks, README links and runnable blocks."""

    def setUp(self) -> None:
        """Create a small repository for each check."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, name: str, text: str) -> None:
        """Write a file within the temporary repository."""
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def test_unclosed_fence_is_reported_with_its_line(self) -> None:
        """Name the page and the line where the block opened."""
        self.write("docs/a.md", "# A\n\n```bash\necho hi\n")
        self.write("docs/ok.md", "```text\nx\n```\n\n~~~\ny\n~~~\n")
        self.assertEqual(
            unclosed_fences(self.root),
            ["docs/a.md:3: fenced block is never closed"],
        )

    def test_a_longer_fence_can_contain_a_shorter_one(self) -> None:
        """Only a fence at least as long closes the block."""
        self.write("a.md", "````md\n```bash\necho\n```\n````\n")
        self.assertEqual(unclosed_fences(self.root), [])

    def test_readme_must_use_absolute_links_for_repository_files(self) -> None:
        """Anchors and URLs pass; a relative file link does not."""
        self.write(
            "README.md",
            "[a](#top) [b](https://github.com/x/y/blob/master/docs/a.md) "
            "[c](docs/a.md)\n\n[d]: mailto:me@example.org\n",
        )
        self.write("docs/a.md", "x\n")
        (message,) = relative_readme_links(self.root)
        self.assertIn("README.md:1", message)
        self.assertIn("'docs/a.md'", message)

    def test_other_pages_may_link_relatively(self) -> None:
        """Only the README is shown outside the repository."""
        self.write("README.md", "No links.\n")
        self.write("docs/a.md", "[b](b.md)\n")
        self.assertEqual(relative_readme_links(self.root), [])

    def test_runnable_blocks_run_in_a_fresh_directory(self) -> None:
        """Skip pip lines, join continuations and honour the exit status."""
        self.write(
            "docs/a.md",
            "```bash runnable\n"
            "pip install something-that-does-not-exist\n"
            "echo hello > out.txt\n"
            "test -s out.txt && \\\n  echo joined\n"
            "false  # exit status 1\n"
            "```\n",
        )
        self.assertEqual(failing_runnable_blocks(self.root), [])
        self.assertFalse((self.root / "out.txt").exists())

    def test_a_failing_command_names_the_page_and_the_line(self) -> None:
        """Report the command, its status and the end of its output."""
        self.write(
            "docs/a.md",
            "Intro\n\n```bash runnable\necho fine\necho oops >&2; exit 3\n```\n",
        )
        (message,) = failing_runnable_blocks(self.root)
        self.assertTrue(message.startswith("docs/a.md:5: "))
        self.assertIn("exited 3, expected 0", message)
        self.assertIn("oops", message)

    def test_a_wrongly_expected_status_fails(self) -> None:
        """A command that exits 0 when 1 was documented is a failure."""
        self.write("a.md", "```bash runnable\ntrue  # exit status 1\n```\n")
        (message,) = failing_runnable_blocks(self.root)
        self.assertIn("exited 0, expected 1", message)

    def test_plain_bash_blocks_are_not_run(self) -> None:
        """Only blocks marked runnable execute."""
        self.write("a.md", "```bash\nexit 9\n```\n\n```text runnable\nexit 9\n```\n")
        self.assertEqual(failing_runnable_blocks(self.root), [])
