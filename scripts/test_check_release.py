"""Exercise the release candidate checks on small fake archives and a fake checkout."""

import io
import shutil
import tarfile
import tempfile
import time
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import TestCase

import check_release as cr

VERSION = "1.2.3"
PYPROJECT = """[build-system]
requires = ["setuptools"]

[project]
name = "kinforge"
version = "{version}"
description = "Forge robot and world models"
requires-python = ">=3.10"
license = "Apache-2.0"

[project.urls]
Homepage = "https://example.org/kinforge"
""".replace("{version}", VERSION)
CHANGELOG = f"# Changelog\n\n## [Unreleased]\n\n## [{VERSION}] - 2027-01-31\n\n### Added\n\n- Old.\n"
METADATA = f"""Metadata-Version: 2.4
Name: kinforge
Version: {VERSION}
Summary: Forge robot and world models
Project-URL: Homepage, https://example.org/kinforge
License-Expression: Apache-2.0
Requires-Python: >=3.10
Description-Content-Type: text/markdown

# Kinforge

See [the docs](https://example.org/docs) and [the top](#kinforge).
"""
PACKAGE = {
    "kinforge/__init__.py": b"",
    "kinforge/cli.py": b"",
    "kinforge/demo/dual_arm.json": b"{}",
    "kinforge/examples/industrial_arm.json": b"{}",
    **{f"kinforge/schema/{name}": b"{}" for name in cr.SCHEMAS},
}


def wheel_files(metadata: str = METADATA) -> dict[str, bytes]:
    info = f"kinforge-{VERSION}.dist-info/"
    return {
        **PACKAGE,
        info + "METADATA": metadata.encode(),
        info + "entry_points.txt": b"[console_scripts]\nkinforge = kinforge.cli:main\n",
        info + "licenses/LICENSE": b"licence",
        info + "licenses/NOTICE": b"notice",
    }


def sdist_files(metadata: str = METADATA) -> dict[str, bytes]:
    return {
        **PACKAGE,
        "PKG-INFO": metadata.encode(),
        "pyproject.toml": PYPROJECT.encode(),
        "README.md": b"# Kinforge",
        "LICENSE": b"licence",
        "NOTICE": b"notice",
        "MANIFEST.in": b"graft examples",
        "examples/industrial_arm.json": b"{}",
        "tests/fixtures/a.json": b"{}",
        "tests/golden/a.sdf": b"<sdf/>",
    }


def write_wheel(path: Path, files: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(zipfile.ZipInfo(name, (2027, 1, 31, 0, 0, 0)), data)


def write_sdist(
    path: Path, files: dict[str, bytes], mtime: float = 1_800_000_000
) -> None:
    with tarfile.open(path, "w:gz") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(f"kinforge-{VERSION}/{name}")
            info.size, info.mtime, info.mode = len(data), mtime, 0o644
            archive.addfile(info, io.BytesIO(data))


class ReleaseTests(TestCase):
    """Each failure mode is reported, and a good candidate passes."""

    def setUp(self) -> None:
        """Create a checkout and a dist folder that agree."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.root = self.tmp / "repo"
        (self.root / "changelog.d").mkdir(parents=True)
        (self.root / "scripts").mkdir()
        shutil.copy(
            Path(__file__).with_name("collect_changelog.py"), self.root / "scripts"
        )
        (self.root / "pyproject.toml").write_text(PYPROJECT)
        (self.root / "CHANGELOG.md").write_text(CHANGELOG)
        self.dist = self.tmp / "dist"
        self.dist.mkdir()
        self.build()

    def build(self, wheel=None, sdist=None) -> None:
        """Write the wheel and the sdist with the given members."""
        write_wheel(
            self.dist / f"kinforge-{VERSION}-py3-none-any.whl", wheel or wheel_files()
        )
        write_sdist(self.dist / f"kinforge-{VERSION}.tar.gz", sdist or sdist_files())

    def run_check(self, *extra: str) -> tuple[int, str]:
        """Run ``check`` and return its status and output."""
        out = io.StringIO()
        with redirect_stdout(out):
            code = cr.main(["check", str(self.dist), "--root", str(self.root), *extra])
        return code, out.getvalue()

    def test_the_tag_command_accepts_only_v_plus_the_version(self) -> None:
        """The release guard: the tag must be v plus project.version."""
        for tag, want in ((f"v{VERSION}", 0), (VERSION, 1), ("v9.9.9", 1)):
            out = io.StringIO()
            with redirect_stdout(out):
                code = cr.main(["tag", tag, "--root", str(self.root)])
            self.assertEqual(code, want, out.getvalue())

    def test_a_good_candidate_passes(self) -> None:
        """Everything agrees: no problem, the tag included."""
        code, text = self.run_check("--tag", f"v{VERSION}")
        self.assertEqual(code, 0, text)
        self.assertIn("release candidate checks passed", text)
        self.assertNotIn("FAIL", text)

    def test_a_wrong_tag_is_named(self) -> None:
        """The tag must be v plus the project version."""
        code, text = self.run_check("--tag", "v9.9.9")
        self.assertEqual(code, 1)
        self.assertIn(f"tag 'v9.9.9' must be 'v{VERSION}'", text)

    def test_a_version_that_differs_from_pyproject_fails_in_both_archives(self) -> None:
        """Wheel and sdist metadata are compared with pyproject.toml."""
        stale = METADATA.replace(f"Version: {VERSION}", "Version: 1.2.2")
        self.build(wheel_files(stale), sdist_files(stale))
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("wheel Version is '1.2.2'", text)
        self.assertIn("sdist Version is '1.2.2'", text)

    def test_placeholder_and_missing_metadata_are_reported(self) -> None:
        """A TODO in the metadata, no Homepage and no summary each fail."""
        bad = METADATA.replace(
            "Summary: Forge robot and world models", "Summary: TODO write a summary"
        )
        bad = bad.replace("Project-URL: Homepage, https://example.org/kinforge\n", "")
        self.build(wheel_files(bad))
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("placeholder text", text)
        self.assertIn("wheel has no Homepage Project-URL", text)

    def test_relative_links_in_the_description_fail(self) -> None:
        """PyPI shows the description outside the repository."""
        bad = METADATA + "\nSee [the guide](docs/guide.md).\n"
        self.build(wheel_files(bad))
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("relative links that PyPI cannot resolve: docs/guide.md", text)

    def test_a_missing_schema_or_a_stray_test_in_the_wheel_fails(self) -> None:
        """The wheel must hold the schemas and no tests."""
        files = wheel_files()
        del files["kinforge/schema/v1.1.json"]
        files["tests/test_x.py"] = b""
        self.build(files)
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("wheel is missing kinforge/schema/v1.1.json", text)
        self.assertIn(
            "wheel ships files that do not belong in it: tests/test_x.py", text
        )

    def test_an_sdist_without_goldens_or_with_a_cache_folder_fails(self) -> None:
        """The sdist must carry fixtures and goldens, and no caches."""
        files = sdist_files()
        del files["tests/golden/a.sdf"]
        files["kinforge/__pycache__/x.pyc"] = b""
        self.build(sdist=files)
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("sdist has 0 files under tests/golden/", text)
        self.assertIn("sdist ships files that do not belong in it", text)

    def test_the_changelog_needs_a_dated_heading_and_no_fragments_left(self) -> None:
        """Strict mode is what a real release uses."""
        (self.root / "CHANGELOG.md").write_text("# Changelog\n\n## [Unreleased]\n")
        (self.root / "changelog.d" / "5.added.md").write_text("**New:** thing\n")
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn(f"no '## [{VERSION}] - YYYY-MM-DD' heading", text)
        self.assertIn("still holds 1 unreleased fragments", text)

    def test_a_rehearsal_folds_the_fragments_in_a_copy_and_writes_nothing(self) -> None:
        """Fragments are expected before a release; the repository stays as it is."""
        (self.root / "CHANGELOG.md").write_text("# Changelog\n\n## [Unreleased]\n")
        fragment = self.root / "changelog.d" / "5.added.md"
        fragment.write_text("**New:** thing\n")
        code, text = self.run_check("--rehearse")
        self.assertEqual(code, 0, text)
        self.assertIn("1 fragments fold into a 1.2.3 section of 1 entries", text)
        self.assertTrue(fragment.exists())
        self.assertNotIn("[1.2.3]", (self.root / "CHANGELOG.md").read_text())

    def test_a_rehearsal_of_the_release_commit_accepts_a_folded_changelog(self) -> None:
        """On the release commit the fragments are already folded: nothing to fold is right."""
        (self.root / "CHANGELOG.md").write_text(
            f"# Changelog\n\n## [Unreleased]\n\n## [{VERSION}] - 2026-12-15\n\n### Added\n\n- thing\n"
        )
        code, text = self.run_check("--rehearse")
        self.assertEqual(code, 0, text)
        self.assertIn(f"CHANGELOG.md has a dated section for {VERSION}", text)
        self.assertIn("changelog.d holds no unreleased fragments", text)

    def test_a_badly_named_fragment_fails_the_rehearsal(self) -> None:
        """The mistake shows now, not at release time."""
        (self.root / "changelog.d" / "oops.md").write_text("**New:** thing\n")
        code, text = self.run_check("--rehearse")
        self.assertEqual(code, 1)
        self.assertIn("cannot be folded", text)
        self.assertIn("oops.md", text)

    def test_sums_are_written_in_sha256sum_format_and_verified(self) -> None:
        """``sums`` writes, ``check`` verifies, and a changed file is caught."""
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cr.main(["sums", str(self.dist)]), 0)
        lines = (self.dist / "SHA256SUMS").read_text().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertRegex(lines[0], r"^[0-9a-f]{64}  kinforge-")
        self.assertEqual(self.run_check()[0], 0)
        with (self.dist / f"kinforge-{VERSION}.tar.gz").open("ab") as handle:
            handle.write(b"x")
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("SHA256SUMS does not match kinforge-1.2.3.tar.gz", text)

    def test_a_release_requires_the_checksum_file(self) -> None:
        """Without --require-sums a missing SHA256SUMS is skipped; with it, a failure."""
        code, text = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("skip  no SHA256SUMS to verify", text)
        code, text = self.run_check("--require-sums")
        self.assertEqual(code, 1)
        self.assertIn("there is no SHA256SUMS next to the archives", text)
        with redirect_stdout(io.StringIO()):
            cr.main(["sums", str(self.dist)])
        self.assertEqual(self.run_check("--require-sums")[0], 0)

    def test_a_package_folder_named_build_is_not_a_stray_build_folder(self) -> None:
        """Only the top level of the sdist is checked for build and dist folders."""
        files = sdist_files()
        files["kinforge/build/helper.py"] = b""
        self.build(sdist=files)
        self.assertEqual(self.run_check()[0], 0)
        files["build/lib/x.py"] = b""
        self.build(sdist=files)
        self.assertEqual(self.run_check()[0], 1)

    def test_two_folders_must_hold_exactly_one_wheel_and_one_sdist(self) -> None:
        """An extra archive is an error, not a silent choice."""
        shutil.copy(
            next(self.dist.glob("*.whl")), self.dist / "kinforge-9.9.9-py3-none-any.whl"
        )
        with self.assertRaises(SystemExit):
            self.run_check()


class CompareTests(TestCase):
    """Reproducibility: wheels by bytes, sdists by members."""

    def setUp(self) -> None:
        """Create two dist folders from the same members."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.a, self.b = self.tmp / "a", self.tmp / "b"
        for folder in (self.a, self.b):
            folder.mkdir()
            write_wheel(folder / f"kinforge-{VERSION}-py3-none-any.whl", wheel_files())
            write_sdist(folder / f"kinforge-{VERSION}.tar.gz", sdist_files())

    def compare(self) -> tuple[int, str]:
        """Run ``compare`` and return its status and output."""
        out = io.StringIO()
        with redirect_stdout(out):
            code = cr.main(["compare", str(self.a), str(self.b)])
        return code, out.getvalue()

    def test_identical_builds_agree(self) -> None:
        """Equal wheels and equal sdist members pass."""
        code, text = self.compare()
        self.assertEqual(code, 0, text)
        self.assertIn("byte for byte equal", text)

    def test_an_sdist_that_differs_only_in_mtime_still_agrees(self) -> None:
        """tar and gzip record the build time; the contents are what counts."""
        write_sdist(
            self.b / f"kinforge-{VERSION}.tar.gz", sdist_files(), mtime=time.time()
        )
        code, text = self.compare()
        self.assertEqual(code, 0, text)
        self.assertIn("the sdist archives differ in bytes", text)

    def test_a_changed_wheel_or_sdist_member_is_a_failure(self) -> None:
        """Different content is not reproducible."""
        files = sdist_files()
        files["examples/industrial_arm.json"] = b'{"x": 1}'
        write_sdist(self.b / f"kinforge-{VERSION}.tar.gz", files)
        files = wheel_files()
        files["kinforge/cli.py"] = b"# changed"
        write_wheel(self.b / f"kinforge-{VERSION}-py3-none-any.whl", files)
        code, text = self.compare()
        self.assertEqual(code, 1)
        self.assertIn("the wheels differ: kinforge/cli.py changed", text)
        self.assertIn("examples/industrial_arm.json changed", text)

    def test_wheels_that_differ_only_in_bytes_say_so(self) -> None:
        """Same members and contents but a different archive (member times)."""
        with zipfile.ZipFile(
            self.b / f"kinforge-{VERSION}-py3-none-any.whl", "w"
        ) as archive:
            for name, data in wheel_files().items():
                archive.writestr(zipfile.ZipInfo(name, (2030, 6, 1, 0, 0, 0)), data)
        code, text = self.compare()
        self.assertEqual(code, 1)
        self.assertIn(
            "the wheels differ in the archive bytes only (member times or order)", text
        )
