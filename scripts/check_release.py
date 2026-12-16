"""Verify a release candidate without publishing it (standard library only).

    python scripts/check_release.py check DIST_DIR [--tag vX.Y.Z] [--rehearse] [--require-sums]
    python scripts/check_release.py compare DIST_A DIST_B
    python scripts/check_release.py sums DIST_DIR
    python scripts/check_release.py tag vX.Y.Z

``check`` looks at the wheel and the sdist in DIST_DIR and at the repository they
were built from, and fails on the first thing a release must not ship with:

* the tag, if given, is ``v`` plus ``project.version``;
* the wheel and the sdist each name that version, the project name, the licence
  expression and ``Requires-Python`` of ``pyproject.toml``, and carry a summary, a
  Markdown description, a ``Homepage`` URL and no placeholder text;
* the description has no relative links (PyPI shows it outside the repository);
* the wheel holds the package, the bundled schemas, the demo and the examples,
  the licence files and the ``kinforge`` entry point, and no tests, notebooks or
  bytecode; the sdist holds the sources, ``examples/`` and the test fixtures and
  goldens, and no VCS, report or cache folders;
* ``CHANGELOG.md`` has a dated heading for the version and ``changelog.d/`` holds
  no fragment any more (they were folded in). With ``--rehearse``, which is what a
  rehearsal before the release uses, the fragments are instead folded into a
  temporary copy and the check says what the release section would hold, so a
  badly named fragment fails now and nothing in the repository changes;
* ``SHA256SUMS``, if present, matches the files; with ``--require-sums``, which is what
  a release uses, it must be present.

``compare`` checks that two builds of the same revision agree: the wheels must be
byte for byte equal, and the sdists must hold the same members with the same
modes, sizes and contents. Archive bytes of an sdist differ between builds because
tar and gzip record the build time, so they are reported but not compared.

``sums`` writes ``SHA256SUMS`` (``sha256sum -c`` format) next to the archives.

Nothing here builds, tags, uploads or reads credentials.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import subprocess  # nosec B404
import sys
import tarfile
import tempfile
import zipfile
from datetime import date
from email import message_from_string
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "kinforge"
SCHEMAS = ("v0.json", "v1.json", "v1.1.json", "component-v1.json")
WHEEL_REQUIRED = (
    "kinforge/__init__.py",
    "kinforge/cli.py",
    "kinforge/demo/dual_arm.json",
    "kinforge/examples/industrial_arm.json",
    *(f"kinforge/schema/{name}" for name in SCHEMAS),
)
WHEEL_FORBIDDEN = ("tests/", "notebooks/", "changelog.d/", "docs/", ".github/")
SDIST_REQUIRED = (
    "pyproject.toml",
    "README.md",
    "LICENSE",
    "NOTICE",
    "MANIFEST.in",
    "examples/industrial_arm.json",
    "kinforge/__init__.py",
    *(f"kinforge/schema/{name}" for name in SCHEMAS),
)
SDIST_REQUIRED_FOLDERS = ("tests/fixtures/", "tests/golden/")
# Prefixes of paths below the sdist's top folder, so a package folder named "build" is fine.
SDIST_FORBIDDEN = (".git/", "reports/", ".hypothesis/", ".venv/", "dist/", "build/")
PLACEHOLDERS = re.compile(r"\b(TODO|FIXME|XXX|CHANGEME|UNKNOWN)\b")
# Inline Markdown links only: a second, weaker net. scripts/check_docs.py is the one that
# rejects relative README links with a real parser (reference links, HTML, code spans).
RELATIVE_LINK = re.compile(r"\]\(\s*(?!https?://|mailto:|#)([^)\s]+)")


class Failures(list):
    """The problems found; ``ok`` and ``fail`` record each check as one line."""

    def ok(self, what: str) -> None:
        print(f"ok    {what}")

    def fail(self, what: str) -> None:
        print(f"FAIL  {what}")
        self.append(what)


def project_table(root: Path) -> dict[str, str]:
    """``name``, ``version``, ``license`` and ``requires-python`` from pyproject.toml."""
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    section = re.search(r"(?ms)^\[project\]\n(.*?)(?=^\[)", text)
    if section is None:
        raise SystemExit("pyproject.toml has no [project] table")
    found = {}
    for key in ("name", "version", "license", "requires-python"):
        match = re.search(rf'(?m)^{key}\s*=\s*"([^"]*)"', section[1])
        if match is None:
            raise SystemExit(f"pyproject.toml has no project.{key}")
        found[key] = match[1]
    return found


def read_metadata(raw: str):
    """A parsed core-metadata message with its long description attached."""
    message = message_from_string(raw)
    if message.get_payload() and not message.get("Description"):
        message["Description"] = message.get_payload()
    return message


def wheel_members(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {
            i.filename: archive.read(i) for i in archive.infolist() if not i.is_dir()
        }


def sdist_members(path: Path) -> dict[str, tuple[int, int, bytes]]:
    """Member name below the top folder to (mode, size, content)."""
    found = {}
    with tarfile.open(path) as archive:
        for member in archive.getmembers():
            if member.isfile():
                name = (
                    member.name.split("/", 1)[1] if "/" in member.name else member.name
                )
                handle = archive.extractfile(member)
                assert handle is not None
                found[name] = (member.mode, member.size, handle.read())
    return found


def check_metadata(
    label: str, message, project: dict[str, str], found: Failures
) -> None:
    for header, want in (
        ("Name", project["name"]),
        ("Version", project["version"]),
        ("License-Expression", project["license"]),
        ("Requires-Python", project["requires-python"]),
    ):
        got = message.get(header)
        if got is not None and header == "Name":
            got = got.lower().replace("_", "-")
        if got == want:
            found.ok(f"{label} {header} is {want}")
        else:
            found.fail(f"{label} {header} is {got!r}, pyproject.toml says {want!r}")
    if message.get("Summary", "").strip():
        found.ok(f"{label} has a summary")
    else:
        found.fail(f"{label} has no Summary")
    if any(u.startswith("Homepage, ") for u in message.get_all("Project-URL", [])):
        found.ok(f"{label} has a Homepage URL")
    else:
        found.fail(f"{label} has no Homepage Project-URL")
    if message.get("Description-Content-Type", "").startswith("text/markdown"):
        found.ok(f"{label} description is Markdown")
    else:
        found.fail(f"{label} Description-Content-Type is not text/markdown")
    description = message.get("Description", "")
    if not description.strip():
        found.fail(f"{label} has an empty description")
    links = sorted(set(RELATIVE_LINK.findall(description)))
    if links:
        found.fail(
            f"{label} description has relative links that PyPI cannot resolve: "
            + ", ".join(links[:5])
        )
    else:
        found.ok(f"{label} description has no relative links")
    for header, value in message.items():
        if header != "Description" and PLACEHOLDERS.search(value):
            found.fail(
                f"{label} metadata {header} holds placeholder text: {value[:60]!r}"
            )


def check_wheel(path: Path, project: dict[str, str], found: Failures) -> None:
    members = wheel_members(path)
    dist_info = f"{NAME}-{project['version']}.dist-info/"
    raw = members.get(dist_info + "METADATA")
    if raw is None:
        found.fail(f"{path.name} has no {dist_info}METADATA")
        return
    check_metadata("wheel", read_metadata(raw.decode("utf-8")), project, found)
    for name in WHEEL_REQUIRED:
        (found.ok if name in members else found.fail)(
            f"wheel {'has' if name in members else 'is missing'} {name}"
        )
    for folder in (dist_info + "licenses/LICENSE", dist_info + "licenses/NOTICE"):
        (found.ok if folder in members else found.fail)(
            f"wheel {'has' if folder in members else 'is missing'} {folder}"
        )
    entry = members.get(dist_info + "entry_points.txt", b"").decode("utf-8")
    if re.search(r"(?m)^kinforge\s*=\s*kinforge\.cli:main$", entry):
        found.ok("wheel has the kinforge entry point")
    else:
        found.fail("wheel has no 'kinforge = kinforge.cli:main' entry point")
    stray = sorted(
        n
        for n in members
        if n.startswith(WHEEL_FORBIDDEN) or "__pycache__" in n or n.endswith(".pyc")
    )
    if stray:
        found.fail(
            f"wheel ships files that do not belong in it: {', '.join(stray[:5])}"
        )
    else:
        found.ok("wheel ships no tests, notebooks, docs or bytecode")


def check_sdist(path: Path, project: dict[str, str], found: Failures) -> None:
    with tarfile.open(path) as archive:
        tops = {m.name.split("/", 1)[0] for m in archive.getmembers()}
    expected_top = f"{NAME}-{project['version']}"
    if tops == {expected_top}:
        found.ok(f"sdist unpacks into {expected_top}/")
    else:
        found.fail(f"sdist top folders are {sorted(tops)}, expected {expected_top}")
    members = sdist_members(path)
    raw = members.get("PKG-INFO")
    if raw is None:
        found.fail("sdist has no PKG-INFO")
    else:
        check_metadata("sdist", read_metadata(raw[2].decode("utf-8")), project, found)
    for name in SDIST_REQUIRED:
        (found.ok if name in members else found.fail)(
            f"sdist {'has' if name in members else 'is missing'} {name}"
        )
    for folder in SDIST_REQUIRED_FOLDERS:
        count = sum(1 for n in members if n.startswith(folder))
        (found.ok if count else found.fail)(f"sdist has {count} files under {folder}")
    stray = sorted(
        n
        for n in members
        if any(n.startswith(f) for f in SDIST_FORBIDDEN)
        or "__pycache__" in n
        or n.endswith(".pyc")
    )
    if stray:
        found.fail(
            f"sdist ships files that do not belong in it: {', '.join(stray[:5])}"
        )
    else:
        found.ok("sdist ships no VCS, report, cache or build folders")


def fold(root: Path, version: str, today: str) -> tuple[bool, str]:
    """Fold the fragments into a copy of the changelog; the repository is untouched."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(root / "CHANGELOG.md", work / "CHANGELOG.md")
        shutil.copytree(root / "changelog.d", work / "changelog.d")
        done = subprocess.run(  # nosec B603
            [
                sys.executable,
                str(root / "scripts" / "collect_changelog.py"),
                "--root",
                str(work),
                "--release",
                version,
                "--date",
                today,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode != 0:
            return False, (done.stderr or done.stdout).strip()
        released = (work / "CHANGELOG.md").read_text(encoding="utf-8")
    section = re.search(
        rf"(?ms)^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## \[|\Z)", released
    )
    return True, section[1] if section else ""


def check_changelog(root: Path, version: str, rehearse: bool, found: Failures) -> None:
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    dated = re.search(
        rf"(?m)^## \[{re.escape(version)}\] - \d{{4}}-\d{{2}}-\d{{2}}\s*$", text
    )
    fragments = sorted(
        p.name
        for p in (root / "changelog.d").glob("*.md")
        if p.name.lower() != "readme.md"
    )
    if rehearse:
        if dated and not fragments:
            # The release commit itself: already folded, so check it as a release would.
            found.ok(f"CHANGELOG.md has a dated section for {version}")
            found.ok("changelog.d holds no unreleased fragments")
            return
        if dated:
            found.ok(f"CHANGELOG.md already has a dated section for {version}")
        ok, detail = fold(root, version, date.today().isoformat())
        if not ok:
            found.fail(
                f"the changelog fragments cannot be folded into a release: {detail}"
            )
        else:
            entries = len(re.findall(r"(?m)^- ", detail))
            found.ok(
                f"{len(fragments)} fragments fold into a {version} section of {entries} entries "
                "(rehearsal: nothing was written)"
            )
        return
    if dated:
        found.ok(f"CHANGELOG.md has a dated section for {version}")
    else:
        found.fail(f"CHANGELOG.md has no '## [{version}] - YYYY-MM-DD' heading")
    if fragments:
        found.fail(
            f"changelog.d still holds {len(fragments)} unreleased fragments "
            f"(run scripts/collect_changelog.py --release {version}): {', '.join(fragments[:5])}"
        )
    else:
        found.ok("changelog.d holds no unreleased fragments")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_sums(dist: Path, found: Failures, required: bool = False) -> None:
    sums = dist / "SHA256SUMS"
    if not sums.is_file():
        if required:
            found.fail(
                "there is no SHA256SUMS next to the archives (write it with 'sums')"
            )
        else:
            print("skip  no SHA256SUMS to verify")
        return
    names = set()
    for line in sums.read_text(encoding="utf-8").splitlines():
        digest, _, name = line.partition("  ")
        names.add(name)
        target = dist / name
        if target.is_file() and sha256(target) == digest:
            found.ok(f"SHA256SUMS matches {name}")
        else:
            found.fail(f"SHA256SUMS does not match {name}")
    archives = {
        p.name
        for p in dist.iterdir()
        if p.suffix == ".whl" or p.name.endswith(".tar.gz")
    }
    if archives - names:
        found.fail(f"SHA256SUMS does not list {', '.join(sorted(archives - names))}")


def archives(dist: Path) -> tuple[Path, Path]:
    wheels, sdists = sorted(dist.glob("*.whl")), sorted(dist.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sdists) != 1:
        raise SystemExit(
            f"{dist} must hold exactly one wheel and one sdist, found {len(wheels)} and {len(sdists)}"
        )
    return wheels[0], sdists[0]


def run_tag(args: argparse.Namespace) -> int:
    """Exit 1 unless ``args.tag`` is ``v`` plus ``project.version`` (the release guard)."""
    project = project_table(Path(args.root).resolve())
    expected = "v" + project["version"]
    if args.tag == expected:
        print(f"ok    tag {args.tag} is v + project.version")
        return 0
    print(
        f"FAIL  tag {args.tag!r} must be {expected!r} "
        f"(project.version is {project['version']})"
    )
    return 1


def run_check(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    dist = Path(args.dist).resolve()
    project = project_table(root)
    found = Failures()
    if args.tag:
        expected = "v" + project["version"]
        if args.tag == expected:
            found.ok(f"tag {args.tag} is v + project.version")
        else:
            found.fail(
                f"tag {args.tag!r} must be {expected!r} (project.version is {project['version']})"
            )
    wheel, sdist = archives(dist)
    for path, suffix in (
        (wheel, f"-{project['version']}-py3-none-any.whl"),
        (sdist, f"-{project['version']}.tar.gz"),
    ):
        (found.ok if path.name == NAME + suffix else found.fail)(
            f"{path.name} is named for {project['version']}"
        )
    check_wheel(wheel, project, found)
    check_sdist(sdist, project, found)
    check_changelog(root, project["version"], args.rehearse, found)
    check_sums(dist, found, args.require_sums)
    print(
        f"\n{len(found)} problem(s)" if found else "\nrelease candidate checks passed"
    )
    return int(bool(found))


def run_compare(args: argparse.Namespace) -> int:
    first, second = Path(args.first).resolve(), Path(args.second).resolve()
    (wheel_a, sdist_a), (wheel_b, sdist_b) = archives(first), archives(second)
    found = Failures()
    if sha256(wheel_a) == sha256(wheel_b):
        found.ok(f"the wheels are byte for byte equal ({sha256(wheel_a)[:16]}...)")
    else:
        wheel_a_members, wheel_b_members = wheel_members(wheel_a), wheel_members(
            wheel_b
        )
        changed_files = sorted(
            n
            for n in wheel_a_members.keys() & wheel_b_members.keys()
            if wheel_a_members[n] != wheel_b_members[n]
        )
        only = sorted(wheel_a_members.keys() ^ wheel_b_members.keys())
        detail = [
            *(f"{n} changed" for n in changed_files[:5]),
            *(f"{n} in one only" for n in only[:5]),
        ]
        found.fail(
            "the wheels differ"
            + (
                ": " + ", ".join(detail)
                if detail
                else " in the archive bytes only (member times or order)"
            )
        )
    members_a, members_b = sdist_members(sdist_a), sdist_members(sdist_b)
    changed = sorted(
        n for n in members_a.keys() & members_b.keys() if members_a[n] != members_b[n]
    )
    only = sorted(members_a.keys() ^ members_b.keys())
    if changed or only:
        found.fail(
            "the sdists differ: "
            + ", ".join(
                [
                    *(f"{n} changed" for n in changed[:5]),
                    *(f"{n} in one only" for n in only[:5]),
                ]
            )
        )
    else:
        found.ok(
            f"the sdists hold the same {len(members_a)} files with the same modes, sizes and contents"
        )
    if sha256(sdist_a) != sha256(sdist_b):
        print(
            "note  the sdist archives differ in bytes: tar and gzip record the build time"
        )
    return int(bool(found))


def run_sums(args: argparse.Namespace) -> int:
    dist = Path(args.dist).resolve()
    wheel, sdist = archives(dist)
    lines = [
        f"{sha256(path)}  {path.name}"
        for path in sorted((wheel, sdist), key=lambda p: p.name)
    ]
    (dist / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run one subcommand; exit 1 when any check fails."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="verify the archives and the repository")
    check.add_argument("dist", help="folder with one wheel and one sdist")
    check.add_argument("--tag", help="the release tag, for example v1.2.0")
    check.add_argument(
        "--rehearse", action="store_true", help="fold the changelog fragments in a copy"
    )
    check.add_argument(
        "--require-sums",
        action="store_true",
        help="fail when SHA256SUMS is missing (a release)",
    )
    check.add_argument("--root", default=str(ROOT), help=argparse.SUPPRESS)
    check.set_defaults(run=run_check)
    compare = sub.add_parser("compare", help="check that two builds agree")
    compare.add_argument("first")
    compare.add_argument("second")
    compare.set_defaults(run=run_compare)
    tag = sub.add_parser("tag", help="check that a tag is v plus project.version")
    tag.add_argument("tag", help="the release tag, for example v1.2.0")
    tag.add_argument("--root", default=str(ROOT), help=argparse.SUPPRESS)
    tag.set_defaults(run=run_tag)
    sums = sub.add_parser("sums", help="write SHA256SUMS next to the archives")
    sums.add_argument("dist")
    sums.set_defaults(run=run_sums)
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
