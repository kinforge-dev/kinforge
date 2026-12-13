"""Exercise the offline Markdown link checker with temporary repositories."""

import io
import runpy
import shutil
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from check_links import broken_links


class LinkTests(TestCase):
    """Verify Markdown destinations, anchors and diagnostics."""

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

    def test_relative_files_anchors_and_url_decoding(self) -> None:
        """Resolve nested paths, same-page anchors and GitHub headings."""
        self.write(
            "docs/guide (v1).md",
            "# What's **New**? ##\n"
            "## What's New?\n"
            "## `Foo_bar` & Θ!\n\n"
            "Nested [Docs](../README.md)\n"
            "===========================\n"
            '<a name="named-target"></a>\n'
            "[same page](#whats-new)\n",
        )
        self.write(
            "README.md",
            '[guide](<docs/guide (v1).md#whats-new-1> "title")\n'
            "[encoded](docs/guide%20%28v1%29.md?raw=false#foo_bar--%CE%B8)\n"
            "[balanced](docs/guide(v2).md#section)\n"
            "[setext](<docs/guide (v1).md#nested-docs>)\n"
            "[custom](<docs/guide (v1).md#named-target>)\n"
            "[root relative](/docs/guide(v2).md)\n"
            "[source lines](script.py#L1-L2)\n"
            "[folder](docs/)\n",
        )
        self.write("docs/guide(v2).md", "# Section\n")
        self.write("script.py", "# first\n# second\n")
        self.assertEqual(broken_links(self.root), [])

    def test_broken_destinations_include_source_lines(self) -> None:
        """Check inline links, linked images, reference definitions and ranges."""
        self.write("target.md", "# Actual\n")
        self.write("script.py", "# only line\n")
        self.write(
            "README.md",
            "# Guide\n"
            "[outer [label]](missing.md) [anchor](target.md#missing)\n"
            "\n"
            "[![broken thumbnail](missing.png)](target.md#actual)\n"
            "[bad same-page anchor](#absent)\n"
            "[out-of-range](script.py#L1-L3)\n"
            "[reference][id]\n"
            "[id]:\n"
            '  missing-ref.md "A title"\n'
            "[wrapped\n"
            "label](missing-wrapped.md)\n",
        )
        issues = broken_links(self.root)
        self.assertEqual(
            issues,
            [
                "README.md:2: missing repository target in 'missing.md'",
                "README.md:2: missing anchor in 'target.md#missing'",
                "README.md:4: missing repository target in 'missing.png'",
                "README.md:5: missing anchor in '#absent'",
                "README.md:6: missing anchor in 'script.py#L1-L3'",
                "README.md:8: missing repository target in 'missing-ref.md'",
                "README.md:10: missing repository target in 'missing-wrapped.md'",
            ],
        )

    def test_ignore_non_links_and_excluded_directories(self) -> None:
        """Ignore code, comments, external URLs and generated build trees."""
        self.write(
            "README.md",
            "<!-- [ignored](comment.md) -->\n"
            "`[ignored](inline.md)`\n"
            "\n"
            "````md\n"
            "# Code heading\n"
            "```\n"
            "[ignored](fenced.md)\n"
            "````\n"
            "> ~~~md\n"
            "> [ignored](quoted.md)\n"
            "> ~~~\n"
            "\n"
            "    [ignored](indented.md)\n"
            "\n"
            "[remote](https://example.com/none#missing)\n"
            "[host](//example.com/none)\n"
            "[mail](mailto:example@example.com)\n"
            "\\[escaped](escaped.md)\n"
            "[not a real heading](#code-heading)\n",
        )
        for name in (".git", "build", "dist", ".venv", "docs/build", "reports"):
            self.write(f"{name}/generated.md", "[ignored](no-file.md)\n")
        self.assertEqual(
            broken_links(self.root),
            ["README.md:19: missing anchor in '#code-heading'"],
        )

    def test_cli_exit_code(self) -> None:
        """Return a failing status for broken links and zero on a clean tree."""
        script = self.root / "scripts/check_links.py"
        script.parent.mkdir()
        shutil.copyfile(Path(__file__).with_name("check_links.py"), script)
        self.write(".github/guide.md", "[broken](missing.md)\n")
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as raised:
            runpy.run_path(str(script), run_name="__main__")
        self.assertEqual(raised.exception.code, 1)
        self.assertIn(".github/guide.md:1:", output.getvalue())
        self.write(".github/missing.md", "# Linked file\n")
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as raised:
            runpy.run_path(str(script), run_name="__main__")
        self.assertEqual((raised.exception.code, output.getvalue()), (0, ""))

    def test_unclosed_comment_inside_fence_does_not_hide_prose(self) -> None:
        """Treat a comment marker inside code as example content."""
        self.write(
            "README.md",
            "```html\n<!-- comment example\n```\n\n[broken](missing.md)\n",
        )
        self.assertEqual(
            broken_links(self.root),
            ["README.md:5: missing repository target in 'missing.md'"],
        )
