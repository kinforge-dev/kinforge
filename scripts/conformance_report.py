"""Merge per-target conformance results into ``docs/conformance.md``.

The SDF job (headless Gazebo) and the URDF job (urdfdom and Pinocchio) each write
``conformance-<target>.json``. This script reads them next to the manifest of
cases (``tests/conformance/manifest.json``) and renders the capability table
and the error chart. A case or target without a result is shown as
``untested`` and never counted as a pass.

    python scripts/conformance_report.py --reports DIR [--out PATH]
    python scripts/conformance_report.py --update-manifest

The first form writes Markdown to ``--out`` (default: standard output). Run it on
the committed samples to regenerate ``docs/conformance.md``::

    python scripts/conformance_report.py --reports tests/conformance/sample_results \\
        --out docs/conformance.md

``--update-manifest`` rewrites the expected marker poses from
``forward_kinematics``; use it after an intended kinematics change and review the
diff. Nothing refreshes a committed file during tests or CI.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tests" / "conformance" / "manifest.json"
TEMPLATE = ROOT / "tests" / "conformance" / "conformance.md.in"
TARGETS = {"sdf": "SDF in Gazebo Harmonic", "urdf": "URDF in urdfdom and Pinocchio"}
STATUSES = ("passed", "failed", "skipped", "unsupported")
LABELS = {**{s: s for s in STATUSES}, "untested": "untested"}
BAR = 24


class ReportError(Exception):
    """Unusable input, with the file and the reason in the message."""


def load_manifest(path: Path = MANIFEST) -> dict[str, Any]:
    """The case manifest, checked for the fields this script relies on."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != 1:
        raise ReportError(f"{path}: expected manifest version 1")
    seen: set[str] = set()
    for case in data["cases"]:
        if case["id"] in seen:
            raise ReportError(f"{path}: duplicate case {case['id']!r}")
        seen.add(case["id"])
        for target in case["targets"]:
            if target not in TARGETS:
                raise ReportError(
                    f"{path}: case {case['id']}: unknown target {target!r}"
                )
    return data


def _number(value: Any, where: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ReportError(f"{where}: expected a number or null, got {value!r}")
    if not math.isfinite(value) or value < 0:
        raise ReportError(f"{where}: expected a finite number >= 0, got {value!r}")
    return float(value)


def load_report(path: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    """One target report, checked against the manifest. Raises ``ReportError``."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReportError(f"{path}: cannot read the report: {exc}") from exc
    if data.get("version") != 1 or data.get("target") not in TARGETS:
        raise ReportError(
            f"{path}: expected version 1 and a target of {sorted(TARGETS)}"
        )
    known = {c["id"] for c in manifest["cases"]}
    cases = {}
    for case_id, entry in data.get("cases", {}).items():
        where = f"{path}: case {case_id!r}"
        if case_id not in known:
            raise ReportError(f"{where}: not in the manifest")
        if entry.get("status") not in ("passed", "failed", "skipped"):
            raise ReportError(f"{where}: status must be passed, failed or skipped")
        cases[case_id] = {
            "status": entry["status"],
            "translation_error_m": _number(entry.get("translation_error_m"), where),
            "angle_error_rad": _number(entry.get("angle_error_rad"), where),
            "tolerance_translation_m": _number(
                entry.get("tolerance_translation_m"), where
            ),
            "tolerance_angle_rad": _number(entry.get("tolerance_angle_rad"), where),
            "detail": str(entry.get("detail", "")),
            "measured": str(entry.get("measured", "")),
        }
    tools = {str(k): str(v) for k, v in data.get("tools", {}).items()}
    return {"target": data["target"], "tools": tools, "cases": cases}


def collect(reports: Path, manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Reports by target; a target with no file is absent."""
    found = {}
    for target in TARGETS:
        path = reports / f"conformance-{target}.json"
        if path.is_file():
            found[target] = load_report(path, manifest)
    return found


def result(
    case: dict[str, Any], target: str, reports: dict[str, Any]
) -> dict[str, Any]:
    """The outcome of one case on one target, with ``untested`` when nothing says."""
    support = case["targets"].get(target, {})
    if "unsupported" in support:
        return {"status": "unsupported", "detail": support["unsupported"]}
    entry = reports.get(target, {}).get("cases", {}).get(case["id"])
    if entry is None:
        return {"status": "untested", "detail": ""}
    return entry


def _short(value: float | None, unit: str) -> str:
    return "-" if value is None else f"{value:.1e} {unit}"


def _cell(outcome: dict[str, Any]) -> str:
    text = LABELS[outcome["status"]]
    if outcome["status"] in ("passed", "failed"):
        text += (
            f" ({_short(outcome.get('translation_error_m'), 'm')}, "
            f"{_short(outcome.get('angle_error_rad'), 'rad')})"
        )
    return text


def table(manifest: dict[str, Any], reports: dict[str, Any]) -> str:
    """The capability table: one row per case, one column per target."""
    head = ["Case", "Input", *TARGETS.values()]
    lines = [
        "| " + " | ".join(head) + " |",
        "| " + " | ".join("---" for _ in head) + " |",
    ]
    for case in manifest["cases"]:
        cells = [_cell(result(case, t, reports)) for t in TARGETS]
        lines.append(
            f"| {case['id']} | `{case['input']}` | " + " | ".join(cells) + " |"
        )
    return "\n".join(lines)


def chart(manifest: dict[str, Any], reports: dict[str, Any]) -> str:
    """Translation error as a share of its tolerance, one bar per measured result."""
    rows = []
    for case in manifest["cases"]:
        for target in TARGETS:
            out = result(case, target, reports)
            error, limit = out.get("translation_error_m"), out.get(
                "tolerance_translation_m"
            )
            if out["status"] in ("passed", "failed") and error is not None and limit:
                share = error / limit
                filled = min(BAR, math.ceil(min(share, 1.0) * BAR)) if error > 0 else 0
                bar = "#" * filled + "." * (BAR - filled)
                over = "  EXCEEDS" if share > 1 else ""
                rows.append(
                    f"{case['id']:<16}{target:<5}[{bar}] {share * 100:7.3f}% of "
                    f"{limit:.0e} m{over}"
                )
    if not rows:
        return "No measured results: every case is untested, skipped or unsupported."
    return "\n".join(rows)


def tools(reports: dict[str, Any]) -> str:
    """The tool versions that produced the results, per target."""
    lines = []
    for target, label in TARGETS.items():
        report = reports.get(target)
        if report is None:
            lines.append(f"- {label}: no report (untested)")
            continue
        versions = ", ".join(f"{k} {v}" for k, v in sorted(report["tools"].items()))
        lines.append(f"- {label}: {versions or 'versions not recorded'}")
    return "\n".join(lines)


def how_measured(manifest: dict[str, Any], reports: dict[str, Any]) -> str:
    """Which instant or states each result was taken at, and why a case failed."""
    lines = []
    for case in manifest["cases"]:
        for target in TARGETS:
            out = result(case, target, reports)
            if out["status"] == "untested" or out["status"] == "unsupported":
                continue
            parts = [out.get("measured") or "not stated"]
            if out.get("detail"):
                parts.append(f"detail: {out['detail']}")
            lines.append(f"- {case['id']} on {target}: " + "; ".join(parts))
    return "\n".join(lines) or "No results."


def exclusions(manifest: dict[str, Any]) -> str:
    """Every documented difference between the targets, with its rationale."""
    lines = ["| Case | Target | Feature | Rationale |", "| --- | --- | --- | --- |"]
    for case in manifest["cases"]:
        for item in case.get("exclusions", []):
            lines.append(
                f"| {case['id']} | {item['target']} | {item['feature']} | {item['reason']} |"
            )
    return "\n".join(lines)


def render(manifest: dict[str, Any], reports: dict[str, Any]) -> str:
    """The whole page from the template."""
    text = TEMPLATE.read_text(encoding="utf-8")
    for key, value in {
        "tools": tools(reports),
        "table": table(manifest, reports),
        "chart": chart(manifest, reports),
        "measured": how_measured(manifest, reports),
        "exclusions": exclusions(manifest),
    }.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def _dump(manifest: dict[str, Any]) -> str:
    """Two-space JSON with every list of numbers on one line, so a pose is one line."""
    text = json.dumps(manifest, indent=2)
    return re.sub(r"\[\s*([-0-9.e+,\s]+?)\s*\]", _inline, text) + "\n"


def _inline(match: re.Match[str]) -> str:
    return "[" + re.sub(r"\s+", " ", match[1]).strip() + "]"


def update_manifest(path: Path = MANIFEST) -> bool:
    """Rewrite expected marker poses from forward kinematics. True when changed."""
    sys.path.insert(0, str(ROOT))
    from kinforge.compiler.compiler_v1 import compile_v1
    from kinforge.compiler.kinematics import forward_kinematics
    from kinforge.parser.loader import load_document

    manifest = load_manifest(path)
    for case in manifest["cases"]:
        model = compile_v1(load_document(ROOT / case["input"]))
        world = forward_kinematics(model, mode=case["state"]).world
        case["markers"] = {
            name: {
                "translation": [round(v, 12) + 0.0 for v in world[name].translation],
                "rotation": [
                    round(v, 12) + 0.0 for row in world[name].rotation for v in row
                ],
            }
            for name in sorted(model.frames)
        }
    new = _dump(manifest)
    old = path.read_text(encoding="utf-8")
    path.write_text(new, encoding="utf-8")
    return new != old


def main(argv: list[str] | None = None) -> int:
    """Render the report, or refresh the manifest."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--reports", type=Path, help="folder with conformance-<target>.json"
    )
    parser.add_argument(
        "--out", type=Path, help="write the Markdown here (default stdout)"
    )
    parser.add_argument("--update-manifest", action="store_true")
    parser.add_argument(
        "--manifest", type=Path, default=MANIFEST, help=argparse.SUPPRESS
    )
    args = parser.parse_args(argv)
    try:
        if args.update_manifest:
            print("changed" if update_manifest(args.manifest) else "unchanged")
            return 0
        if args.reports is None:
            parser.error("--reports is required unless --update-manifest is given")
        manifest = load_manifest(args.manifest)
        text = render(manifest, collect(args.reports, manifest))
    except ReportError as exc:
        print(exc, file=sys.stderr)
        return 1
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
