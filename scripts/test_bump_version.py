"""Run with python -m unittest discover -s scripts on the CI tools interpreter."""

import unittest

from bump_version import bump

PROJECT = """[project]
name = "kinforge"
version = "1.1.9"  # package
[tool.example]
version = "1.1.9"
"""


class VersionTests(unittest.TestCase):
    def test_only_project_version_changes(self):
        self.assertEqual(
            bump(PROJECT, PROJECT), ("1.1.10", PROJECT.replace("1.1.9", "1.1.10", 1))
        )

    def test_skip_own_merge_and_manual_release(self):
        self.assertIsNone(bump(PROJECT, PROJECT.replace("1.1.9", "1.1.10", 1)))
        self.assertIsNone(bump(PROJECT, PROJECT.replace("1.1.9", "2.0.0", 1)))

    def test_fail_closed_for_prerelease(self):
        preview = PROJECT.replace("1.1.9", "1.2.0rc1")
        with self.assertRaisesRegex(ValueError, "major.minor.patch"):
            bump(preview, preview)
