#!/usr/bin/env python3
"""Summarize the model changes between two git revisions for a pull request.

    python scripts/model_review.py BASE HEAD OUTDIR [--tests-junit FILE]

Writes ``summary.md``, ``review.json`` and ``junit.xml`` to OUTDIR. The model
files at both revisions are read as data (``git show`` and ``git archive``) and
compared with the Kinforge installed in the running interpreter; nothing from
the head revision is imported or executed. Exit status 0 means the comparison
ran and found no invalid model; 1 means a model is invalid, the comparison is
unavailable (missing or shallow history), or a failing test names a changed
model. A change in a valid model is information, not failure. See
docs/review-package.md.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import subprocess  # nosec B404
import sys
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any
from xml.etree import ElementTree as ET  # nosec B405

from defusedxml.ElementTree import fromstring as parse_xml

from kinforge import api
from kinforge.errors import KinforgeError
from kinforge.review.diff import ComparisonInputError, compare
from kinforge.review.impact import analyze
from kinforge.review.report import escape_markdown, render_json, render_markdown

FORMAT = "kinforge.model-review/1"
MODEL_VERSIONS = ("0.1", "1.0", "1.1")
MAX_JSON_BYTES = 16 * 1024 * 1024
MAX_EXTRACT_FILES = 2000
MAX_EXTRACT_BYTES = 64 * 1024 * 1024
MAX_SUMMARY_BYTES = 900_000  # GITHUB_STEP_SUMMARY allows 1 MiB


class Unavailable(Exception):
    """The comparison cannot run; the message says why."""


@dataclass
class FileChange:
    status: str  # added, removed, modified or renamed
    path: str
    old_path: str | None = None


@dataclass
class FileReport:
    change: FileChange
    ok: bool = True
    reviewed: bool = True  # False: the base tool cannot read the head file
    message: str = ""
    markdown: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    failing_tests: list[str] = field(default_factory=list)


# --- git ------------------------------------------------------------------------


def git(*args: str, cwd: Path, check: bool = True) -> bytes:
    done = subprocess.run(  # nosec B603 B607
        ["git", "--literal-pathspecs", *args],
        cwd=cwd,
        capture_output=True,
        check=False,
        env={"GIT_TERMINAL_PROMPT": "0", "PATH": _path()},
    )
    if check and done.returncode != 0:
        raise Unavailable(
            f"git {args[0]} failed: {done.stderr.decode(errors='replace').strip()}"
        )
    return done.stdout


def _path() -> str:
    import os

    return os.environ.get("PATH", "")


def resolve(rev: str, cwd: Path) -> str:
    out = git("rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}", cwd=cwd)
    return out.decode().strip()


def prepare(base: str, head: str, cwd: Path) -> tuple[str, str, str]:
    """Resolve both revisions and their merge base, refusing shallow history."""
    if git("rev-parse", "--is-shallow-repository", cwd=cwd).strip() == b"true":
        raise Unavailable("the repository is a shallow clone; fetch the full history")
    base_sha, head_sha = resolve(base, cwd), resolve(head, cwd)
    mb = git("merge-base", base_sha, head_sha, cwd=cwd, check=False).decode().strip()
    if not mb:
        raise Unavailable(f"{base} and {head} have no merge base")
    return base_sha, head_sha, mb


def changed_files(mb: str, head: str, cwd: Path) -> list[FileChange]:
    raw = git("diff", "--name-status", "-M", "-z", mb, head, cwd=cwd).split(b"\0")
    fields = [f.decode("utf-8", errors="surrogateescape") for f in raw if f]
    changes: list[FileChange] = []
    i = 0
    while i < len(fields):
        status = fields[i]
        if status[0] in "RC":
            changes.append(FileChange("renamed", fields[i + 2], fields[i + 1]))
            i += 3
        else:
            kind = {"A": "added", "D": "removed"}.get(status[0], "modified")
            changes.append(FileChange(kind, fields[i + 1]))
            i += 2
    return sorted(changes, key=lambda c: (c.path, c.old_path or ""))


def blob(rev: str, path: str, cwd: Path) -> bytes | None:
    done = subprocess.run(  # nosec B603 B607
        ["git", "--literal-pathspecs", "show", f"{rev}:{path}"],
        cwd=cwd,
        capture_output=True,
        check=False,
        env={"GIT_TERMINAL_PROMPT": "0", "PATH": _path()},
    )
    if done.returncode != 0 or len(done.stdout) > MAX_JSON_BYTES:
        return None
    return done.stdout


def is_model(data: bytes | None, any_version: bool = False) -> bool:
    """A Kinforge document: an object with a version and a ``model`` object.

    ``any_version`` also accepts a version this tool does not know, which a pull
    request that adds a schema revision can introduce.
    """
    if data is None or not path_is_json_like(data):
        return False
    try:
        value = json.loads(data)
    except (ValueError, RecursionError):
        return False
    return (
        isinstance(value, dict)
        and (
            value.get("version") in MODEL_VERSIONS
            or (any_version and isinstance(value.get("version"), str))
        )
        and isinstance(value.get("model"), dict)
    )


def path_is_json_like(data: bytes) -> bool:
    return data.lstrip()[:1] == b"{"


# --- extraction -----------------------------------------------------------------


def check_tree_size(rev: str, directory: str, cwd: Path) -> None:
    """Refuse a directory over the extraction limits before git archives it.

    ``git archive`` output is collected in memory, so the sizes come from the
    tree listing first (links and submodules have no extractable size).
    """
    raw = git("ls-tree", "-r", "-l", "-z", rev, "--", directory, cwd=cwd)
    files = size = 0
    for entry in raw.split(b"\0"):
        meta, _, _name = entry.partition(b"\t")
        parts = meta.split()
        if len(parts) != 4 or parts[0] not in (b"100644", b"100755"):
            continue
        files += 1
        size += int(parts[3])
        if files > MAX_EXTRACT_FILES or size > MAX_EXTRACT_BYTES:
            raise Unavailable(f"{directory} is too large to extract for review")


def extract(rev: str, path: str, dest: Path, cwd: Path) -> Path:
    """Write the model file, and its directory tree for components, under ``dest``.

    A file in a subdirectory brings that directory's tree from ``git archive``
    (component files live inside the document's directory); a file in the
    repository root is written alone. Members are checked, never trusted.
    """
    parent = PurePosixPath(path).parent
    if str(parent) == ".":
        data = blob(rev, path, cwd)
        if data is None:
            raise Unavailable(f"{path} cannot be read at {rev[:12]}")
        target = dest / PurePosixPath(path).name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target
    check_tree_size(rev, str(parent), cwd)
    archive = git("archive", "--format=tar", rev, "--", str(parent), cwd=cwd)
    files = size = 0
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar:
            name = PurePosixPath(member.name)
            if name.is_absolute() or ".." in name.parts:
                raise Unavailable(f"unsafe archive member {member.name!r}")
            if member.isdir():
                continue
            if not member.isreg():
                continue  # links and special files are never extracted
            files += 1
            size += member.size
            if files > MAX_EXTRACT_FILES or size > MAX_EXTRACT_BYTES:
                raise Unavailable(f"{parent} is too large to extract for review")
            out = dest / Path(*name.parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            handle = tar.extractfile(member)
            assert handle is not None
            out.write_bytes(handle.read())
    return dest / Path(*PurePosixPath(path).parts)


# --- evaluation -------------------------------------------------------------------


def _error_text(exc: KinforgeError) -> str:
    return "; ".join(
        f"{d.code} {d.pointer or '<root>'}: {d.message}" for d in exc.diagnostics
    ) or str(exc)


def counts(model: Any) -> str:
    return (
        f"{len(model.instances)} instance(s), {len(model.bodies)} body(ies), "
        f"{len(model.joints)} joint(s), {len(model.frames)} frame(s)"
    )


def _not_reviewed(report: FileReport, exc: KinforgeError) -> None:
    """The base tool rejects the head file for features this pull request adds."""
    report.reviewed = False
    report.message = (
        "Not reviewed: uses features this pull request adds; the base branch's "
        f"Kinforge cannot read it ({_error_text(exc)})"
    )
    report.markdown = (
        "**Not reviewed:** uses features this pull request adds; the base "
        "branch's Kinforge cannot read it "
        f"({escape_markdown(_error_text(exc))})\n"
    )


def _failure_markdown(label: str, message: str) -> str:
    """Diagnostics quote names from the pull request, so they are escaped."""
    return f"**{label}** ({escape_markdown(message)})\n"


SCHEMA_PATHS = ("kinforge/schema/", "kinforge/parser/")


def adds_schema_features(changes: list[FileChange]) -> bool:
    """Whether the pull request changes what a model document may contain."""
    return any(
        path.startswith(SCHEMA_PATHS)
        for change in changes
        for path in (change.path, change.old_path or "")
    )


def looks_like_a_newer_schema(exc: KinforgeError) -> bool:
    """Every diagnostic is an unknown field, an unknown value or an unknown version.

    Only these can mean "this file uses something the reading tool predates".
    Anything else (a bad reference, a duplicate name, a negative mass) is a
    real error whatever the schema is. A literal such as ``'box' or 'mesh'`` is
    an unknown value; ``greater than 0`` is a bad one. Validation reports every
    field problem together, so a real error in the same pass keeps the failure.
    """
    found = exc.diagnostics
    return bool(found) and all(
        d.code == "KF102"
        or (
            d.code == "KF103"
            and (
                d.message == "Extra inputs are not permitted"
                or d.message.startswith(("Input should be '", 'Input should be "'))
            )
        )
        for d in found
    )


def review_file(
    change: FileChange,
    base: str,
    head: str,
    mb: str,
    cwd: Path,
    limit: int,
    newer_schema: bool = False,
) -> FileReport | None:
    """Evaluate one changed file, or ``None`` when it is not a model file."""
    old_path = change.old_path or change.path
    old = blob(mb, old_path, cwd) if change.status != "added" else None
    new = blob(head, change.path, cwd) if change.status != "removed" else None
    if not (is_model(old) or is_model(new, any_version=newer_schema)):
        return None
    report = FileReport(change)
    with tempfile.TemporaryDirectory(prefix="kinforge-review-") as tmp:
        root = Path(tmp)
        try:
            if change.status == "removed":
                report.message = "model file removed"
                report.markdown = "The model file was removed.\n"
            elif change.status == "added":
                path = extract(head, change.path, root / "head", cwd)
                model = api.compile(api.load(path))
                report.message = f"new model: {counts(model)}"
                report.markdown = f"New model: {counts(model)}.\n"
            else:
                before = extract(mb, old_path, root / "base", cwd)
                after = extract(head, change.path, root / "head", cwd)
                diff = compare(before, after)
                impact = analyze(diff)
                report.markdown = render_markdown(diff, impact, limit=limit, heading=4)
                report.message = (
                    f"{len(diff.changes)} direct change(s), "
                    f"{len(impact.impacts)} derived"
                )
                report.data = json.loads(render_json(diff, impact))
        except ComparisonInputError as exc:
            if exc.side == "head" and newer_schema and looks_like_a_newer_schema(exc):
                _not_reviewed(report, exc)
            else:
                report.ok = False
                report.message = (
                    f"invalid model on the {exc.side} side: {_error_text(exc)}"
                )
                report.markdown = _failure_markdown("Invalid model", report.message)
        except KinforgeError as exc:
            if (
                change.status == "added"
                and newer_schema
                and looks_like_a_newer_schema(exc)
            ):
                _not_reviewed(report, exc)
            else:
                report.ok = False
                report.message = f"invalid model: {_error_text(exc)}"
                report.markdown = _failure_markdown("Invalid model", report.message)
        except Unavailable as exc:
            report.ok = False
            report.message = str(exc)
            report.markdown = _failure_markdown(
                "Comparison unavailable", report.message
            )
    return report


def names_path(text: str, path: str) -> bool:
    """Whether ``text`` mentions ``path`` as a whole path, not as the end or
    start of a longer one (``a.json`` is not in ``tests/data.json``)."""
    text = re.sub(r"(?<![\w./-])\./", "", text)  # a leading ``./`` is the same path
    pattern = r"(?<![\w./-])" + re.escape(path) + r"(?![\w/-])(?!\.\w)"
    return re.search(pattern, text) is not None


def failing_tests(junit: Path | None) -> list[tuple[str, str]]:
    """(test id, text) of every failed or errored test in a JUnit file."""
    if junit is None:
        return []
    root = parse_xml(junit.read_bytes())
    found = []
    for case in root.iter("testcase"):
        bad = [child for child in case if child.tag in ("failure", "error")]
        if bad:
            text = " ".join(
                [case.get("classname", ""), case.get("name", "")]
                + [(b.get("message") or "") + " " + (b.text or "") for b in bad]
            )
            found.append((f"{case.get('classname', '')}::{case.get('name', '')}", text))
    return found


# --- output -------------------------------------------------------------------------


def heading(item: FileReport) -> str:
    change = item.change
    label = escape_markdown(change.path)
    if change.status == "renamed":
        label = f"{escape_markdown(change.old_path or '')} -> {label}"
    status = "FAILED" if not item.ok else "ok" if item.reviewed else "not reviewed"
    return f"### {label} ({change.status}, {status})"


def build_summary(reports: list[FileReport], problem: str | None) -> str:
    lines = ["## Kinforge model review", ""]
    if problem:
        lines += [f"**Comparison unavailable:** {escape_markdown(problem)}", ""]
    elif not reports:
        lines += ["No model files changed.", ""]
    else:
        bad = sum(not r.ok for r in reports)
        skipped = sum(not r.reviewed for r in reports)
        note = f", {skipped} not reviewed" if skipped else ""
        lines += [f"{len(reports)} model file(s) changed, {bad} failing{note}.", ""]
    for item in reports:
        lines += [heading(item), "", item.markdown.rstrip(), ""]
        for test in item.failing_tests:
            lines += [f"- failing test: {escape_markdown(test)}"]
        if item.failing_tests:
            lines.append("")
    text = "\n".join(lines).rstrip() + "\n"
    encoded = text.encode("utf-8")
    if len(encoded) > MAX_SUMMARY_BYTES:
        text = (
            encoded[:MAX_SUMMARY_BYTES].decode("utf-8", errors="ignore")
            + "\n\n... summary truncated; see review.json for every record.\n"
        )
    return text


def build_junit(reports: list[FileReport], problem: str | None) -> bytes:
    suite = ET.Element("testsuite", name="kinforge-model-review")
    cases: list[tuple[str, str | None]] = [
        ("comparison available", problem),
        *(
            (f"{r.change.path} ({r.change.status})", None if r.ok else r.message)
            for r in reports
        ),
    ]
    skipped = {
        f"{r.change.path} ({r.change.status})": r.message
        for r in reports
        if not r.reviewed
    }
    for name, failure in cases:
        case = ET.SubElement(suite, "testcase", classname="model-review", name=name)
        if failure:
            ET.SubElement(case, "failure", message=failure[:2000])
        elif name in skipped:
            ET.SubElement(case, "skipped", message=skipped[name][:2000])
    suite.set("tests", str(len(cases)))
    suite.set("failures", str(sum(1 for _, f in cases if f)))
    suite.set("skipped", str(len(skipped)))
    return ET.tostring(suite, encoding="utf-8", xml_declaration=True)


def run(
    base: str, head: str, out: Path, junit: Path | None, limit: int, cwd: Path
) -> int:
    reports: list[FileReport] = []
    problem: str | None = None
    shas: dict[str, str] = {}
    try:
        base_sha, head_sha, mb = prepare(base, head, cwd)
        shas = {"base": base_sha, "head": head_sha, "merge_base": mb}
        changes = changed_files(mb, head_sha, cwd)
        newer_schema = adds_schema_features(changes)
        for change in changes:
            if not change.path.endswith(".json"):
                continue
            item = review_file(change, base_sha, head_sha, mb, cwd, limit, newer_schema)
            if item is not None:
                reports.append(item)
        tests = failing_tests(junit)
        for item in reports:
            for test_id, text in tests:
                if names_path(text, item.change.path) or (
                    item.change.old_path and names_path(text, item.change.old_path)
                ):
                    item.failing_tests.append(test_id)
                    item.ok = False
    except Unavailable as exc:
        problem = str(exc)
    ok = problem is None and all(r.ok for r in reports)
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.md").write_text(build_summary(reports, problem), encoding="utf-8")
    (out / "junit.xml").write_bytes(build_junit(reports, problem))
    data = {
        "format": FORMAT,
        "revisions": shas,
        "unavailable": problem,
        "files": [
            {
                "path": r.change.path,
                "old_path": r.change.old_path,
                "status": r.change.status,
                "ok": r.ok,
                "reviewed": r.reviewed,
                "message": r.message,
                "failing_tests": sorted(r.failing_tests),
                "report": r.data or None,
            }
            for r in reports
        ],
    }
    (out / "review.json").write_text(
        json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("base", help="Base revision (a branch, tag or commit)")
    parser.add_argument("head", help="Head revision")
    parser.add_argument("out", type=Path, metavar="OUTDIR", help="Output directory")
    parser.add_argument(
        "--tests-junit",
        type=Path,
        help="JUnit file; failing tests naming a changed model fail the review",
    )
    parser.add_argument(
        "--limit", type=int, default=20, help="Rows per file (default 20)"
    )
    parser.add_argument("--repo", type=Path, default=Path("."), help="Repository root")
    args = parser.parse_args(argv)
    return run(args.base, args.head, args.out, args.tests_junit, args.limit, args.repo)


if __name__ == "__main__":
    sys.exit(main())
