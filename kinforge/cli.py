# PYTHON_ARGCOMPLETE_OK
"""Kinforge command line.

Adding a subcommand takes two edits in this module:

1. Write ``_add_<name>(sub)``: register the parser on ``sub`` and bind its
   handler with ``parser.set_defaults(func=_run_<name>)``.
2. Write ``_run_<name>(args) -> int`` and append ``_add_<name>`` to
   ``SUBCOMMANDS``.

Handlers return the exit status. ``main`` owns logging, error mapping and the
exit-code table (0 ok, 1 invalid model or export failure, 2 usage error,
3 internal error, 4 diff found changes, 5 assertions failed, 6 no tests collected,
7 diff inconclusive).
"""

import argparse
import json
import logging
import os
import sys
import traceback
from dataclasses import asdict
from importlib import resources
from logging import getLogger
from pathlib import Path
from typing import Callable, Sequence

try:
    import argcomplete
except ImportError:  # pragma: no cover - exercised in a subprocess test
    argcomplete = None  # type: ignore[assignment]

from kinforge import api
from kinforge.compiler.compiled import CompiledModel
from kinforge.demo import FILES as DEMO_FILES
from kinforge.errors import KinforgeError, SchemaValidationError
from kinforge.errors import render_text as render_diagnostic
from kinforge.exporters.artifacts import write_artifacts
from kinforge.exporters.capabilities import FEATURES, preflight
from kinforge.lint import load_config as load_lint_config
from kinforge.lint import run_rules
from kinforge.review.diff import DiffResult, Tolerance, compare
from kinforge.review.impact import ImpactResult, analyze
from kinforge.review.query import inspect_model, render_text
from kinforge.review.report import (
    DEFAULT_LIMIT,
    is_partial,
    render_json,
    render_markdown,
)
from kinforge.review.report import render_text as render_diff_text

logger = getLogger(__name__)

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2  # raised by argparse itself
EXIT_INTERNAL = 3
EXIT_CHANGES = 4  # diff found changes matching --fail-on
EXIT_TESTS_FAILED = 5  # test: an assertion failed
EXIT_NO_TESTS = 6  # test: nothing was collected
EXIT_PARTIAL = 7  # diff: nothing matched, but an input was only partly read


class UsageError(Exception):
    """An invalid combination of arguments found after parsing."""


_SHELLS = ("bash", "zsh")


def _compile_file(path: str) -> CompiledModel:
    """Load and compile a document; shared by every command that needs a model."""
    doc = api.load(path)
    version = getattr(doc, "version", None)
    logger.debug(
        "Compiling v1 document"
        if version in ("1.0", "1.1")
        else "Compiling v0 document"
    )
    return api.compile(doc)


# --- build -----------------------------------------------------------------


def _add_build(sub) -> None:
    b = sub.add_parser("build", help="Build model from JSON", parents=[_common()])
    b.add_argument("input", help="Input JSON file")
    b.add_argument("--out", required=True, help="Output file (.sdf or .urdf)")
    b.add_argument("--format", choices=["sdf", "urdf"], default=None)
    b.add_argument(
        "--strict",
        action="store_true",
        help="Fail before writing on mesh findings or capability findings not covered by --allow",
    )
    b.add_argument(
        "--allow",
        action="append",
        choices=FEATURES,
        default=[],
        metavar="FEATURE",
        help="With --strict, accept findings for FEATURE (repeatable; one of: "
        + ", ".join(FEATURES)
        + ")",
    )
    b.add_argument(
        "--instance",
        default=None,
        help="Instance to export as the URDF robot (required for several instances)",
    )
    b.add_argument(
        "--frozen",
        action="store_true",
        help="Refuse to build unless the inputs match the lock file (never writes it)",
    )
    b.add_argument(
        "--lock", metavar="PATH", help="Lock file (default <input stem>.lock.json)"
    )
    b.add_argument(
        "--bundle", metavar="DIR", help="Copy local meshes into a relocatable bundle"
    )
    b.add_argument(
        "--package",
        action="append",
        default=[],
        metavar="NAME=DIR",
        help="Directory for package://NAME/ mesh URIs (repeatable)",
    )
    b.set_defaults(func=_run_build)


def _run_build(args) -> int:
    if args.allow and not args.strict:
        print("kinforge build: error: --allow requires --strict", file=sys.stderr)
        return EXIT_USAGE
    # `forge` reuses this function with its own namespace, which has no lock options.
    frozen, lock = getattr(args, "frozen", False), getattr(args, "lock", None)
    if lock and not frozen:
        print("kinforge build: error: --lock requires --frozen", file=sys.stderr)
        return EXIT_USAGE
    if frozen:
        _verify_frozen(args.input, lock)
    out = Path(args.out)
    fmt = args.format or out.suffix.lstrip(".").lower()
    if fmt not in ("sdf", "urdf"):
        raise KinforgeError(f"Unknown output format {fmt!r}")
    if fmt == "sdf" and args.instance is not None:
        raise UsageError("--instance applies only to URDF output")
    from kinforge.viewer.meshes import parse_packages

    try:
        packages = parse_packages(getattr(args, "package", []))
    except ValueError as exc:
        raise UsageError(f"--package {exc}") from exc
    # The same call a Python user makes: the CLI adds only parsing and printing.
    api.build(
        args.input,
        out,
        target=fmt,
        instance=args.instance,
        strict=args.strict,
        allow=args.allow,
        bundle=getattr(args, "bundle", None),
        packages=packages,
    )
    logger.info(f"✔ Wrote {out}")
    return EXIT_OK


# --- validate --------------------------------------------------------------


def _add_validate(sub) -> None:
    v = sub.add_parser(
        "validate",
        help="Check a JSON model without writing files",
        parents=[_common()],
    )
    v.add_argument("input", help="Input JSON file")
    v.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Diagnostic output format (json prints only the diagnostics array)",
    )
    v.set_defaults(func=_run_validate)


def _run_validate(args) -> int:
    try:
        _compile_file(args.input)
    except KinforgeError as e:
        if args.format == "json":
            print(e.to_json())
        raise
    if args.format == "json":
        print("[]")
    else:
        print(f"✔ {args.input} is valid")
    return EXIT_OK


# --- check -----------------------------------------------------------------


def _add_check(sub) -> None:
    c = sub.add_parser(
        "check",
        help="Report what a target cannot represent, without writing files",
        parents=[_common()],
    )
    c.add_argument("input", help="Input JSON file")
    c.add_argument("--target", required=True, choices=["sdf", "urdf"])
    c.add_argument("--format", choices=["text", "json"], default="text")
    c.set_defaults(func=_run_check)


def _run_check(args) -> int:
    try:
        findings = preflight(_compile_file(args.input), args.target)
    except KinforgeError as e:
        if args.format == "json":
            print(e.to_json())
        raise
    if args.format == "json":
        print(json.dumps([asdict(d) for d in findings], sort_keys=True))
    elif findings:
        for item in findings:
            print(render_diagnostic(item))
    else:
        print(f"✔ {args.input} maps exactly to {args.target}")
    return EXIT_INVALID if any(d.severity == "error" for d in findings) else EXIT_OK


# --- inspect ---------------------------------------------------------------


def _joint_assignment(text: str) -> tuple[str, float]:
    name, sep, value = text.partition("=")
    try:
        if not sep or not name:
            raise ValueError(text)
        return name, float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"expected JOINT=VALUE with a number, got {text!r}"
        ) from None


def _add_inspect(sub) -> None:
    i = sub.add_parser(
        "inspect",
        help="Report ownership, joint state and poses without writing files",
        parents=[_common()],
    )
    i.add_argument("input", help="Input JSON file, or a pre-expanded .urdf file")
    i.add_argument("--frame", help="Only report this body or frame")
    i.add_argument("--relative-to", help="Express poses in this body or frame")
    i.add_argument("--state", choices=["default", "zero"], default="default")
    i.add_argument(
        "--set",
        dest="overrides",
        action="append",
        default=[],
        type=_joint_assignment,
        metavar="JOINT=VALUE",
        help="Override a joint position (m or rad); repeatable",
    )
    i.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="json prints only the report on stdout",
    )
    i.add_argument(
        "--allow-partial",
        action="store_true",
        help="For a .urdf input: import joints outside the subset with a warning",
    )
    i.set_defaults(func=_run_inspect)


def _load_model(path: str, allow_partial: bool = False) -> CompiledModel:
    """Compile a Kinforge JSON document, or read a pre-expanded ``.urdf`` file.

    The reader's coverage warnings go to the log (stderr), never to stdout.
    """
    if Path(path).suffix.lower() != ".urdf":
        return _compile_file(path)
    from kinforge.importers.urdf import read_urdf

    imported = read_urdf(path, allow_partial=allow_partial)
    for item in imported.diagnostics:
        logger.warning("%s", render_diagnostic(item))
    return imported.model


def _run_inspect(args) -> int:
    report = inspect_model(
        _load_model(args.input, args.allow_partial),
        frame=args.frame,
        relative_to=args.relative_to,
        mode=args.state,
        overrides=dict(args.overrides),
    )
    print(report.to_json() if args.format == "json" else render_text(report))
    return EXIT_OK


# --- init ------------------------------------------------------------------


def _add_init(sub) -> None:
    i = sub.add_parser(
        "init",
        help="Copy the demo models into a directory",
        parents=[_common()],
    )
    i.add_argument("dir", metavar="DIR", help="Directory to create or fill")
    i.add_argument("--force", action="store_true", help="Overwrite existing files")
    i.set_defaults(func=_run_init)


def _run_init(args) -> int:
    target = Path(args.dir)
    if target.exists() and not target.is_dir():
        raise KinforgeError(f"{target} exists and is not a directory")
    existing = [name for name in DEMO_FILES if (target / name).exists()]
    if existing and not args.force:
        raise KinforgeError(
            f"Refusing to overwrite {', '.join(existing)} in {target}; "
            "use --force to replace them"
        )
    source = resources.files("kinforge.demo")
    files = {target / name: source.joinpath(name).read_bytes() for name in DEMO_FILES}
    write_artifacts(files)
    print(f"Wrote {len(files)} demo files to {target}")
    return EXIT_OK


# --- lock ------------------------------------------------------------------


def _verify_frozen(document: str, lock: str | None) -> None:
    """Raise ``KF111``/``KF112`` unless the inputs match the lock file."""
    from kinforge.lock import default_lock_path, read_lock, verify_lock

    path = Path(lock) if lock else default_lock_path(document)
    problems = verify_lock(document, read_lock(path), path)
    if problems:
        raise SchemaValidationError(diagnostics=tuple(problems))


def _add_lock(sub) -> None:
    k = sub.add_parser(
        "lock",
        help="Write or refresh the lock file of a document's components and meshes",
        parents=[_common()],
    )
    k.add_argument("input", help="Input JSON file")
    k.add_argument(
        "--lock", metavar="PATH", help="Lock file (default <input stem>.lock.json)"
    )
    k.set_defaults(func=_run_lock)


def _run_lock(args) -> int:
    from kinforge.lock import compute_lock, default_lock_path, render_lock

    path = Path(args.lock) if args.lock else default_lock_path(args.input)
    lock = compute_lock(args.input, path)
    write_artifacts({path: render_lock(lock)})
    print(
        f"Wrote {path} ({len(lock.components)} component(s), "
        f"{len(lock.assets)} asset(s), {len(lock.unlocked)} unlocked)"
    )
    return EXIT_OK


# --- component packages ----------------------------------------------------


def _add_component(sub) -> None:
    c = sub.add_parser(
        "component",
        help="Pack, unpack and check a component package archive",
        parents=[_common()],
    )
    actions = c.add_subparsers(dest="action", required=True, metavar="ACTION")
    pack = actions.add_parser(
        "pack", help="Write a package directory as a deterministic archive"
    )
    pack.add_argument("directory", help="Package directory (has component.json)")
    pack.add_argument("--out", required=True, metavar="FILE", help="Archive to write")
    unpack = actions.add_parser(
        "unpack", help="Verify an archive, then write it to a new directory"
    )
    unpack.add_argument("archive", help="Archive made by 'component pack'")
    unpack.add_argument(
        "--out", required=True, metavar="DIR", help="New or empty directory"
    )
    unpack.add_argument(
        "--sha256",
        metavar="DIGEST",
        help="Digest of the whole archive from a release record",
    )
    check = actions.add_parser(
        "check",
        help="Verify an archive or an unpacked package: digests, lock, fixture, licences",
    )
    check.add_argument(
        "source", help="An archive file or an unpacked package directory"
    )
    check.add_argument(
        "--sha256",
        metavar="DIGEST",
        help="Digest of the whole archive from a release record",
    )
    check.add_argument(
        "--allow-unlicensed",
        action="store_true",
        help="Do not fail on files without an SPDX licence entry",
    )
    c.set_defaults(func=_run_component)


def _run_component(args) -> int:
    from kinforge.components import check_package, distribution_checklist, pack, unpack
    from kinforge.components.archive import manifest_of_directory

    if args.action == "pack":
        digest = pack(args.directory, args.out)
        print(f"Wrote {args.out}\nsha256 {digest}")
        return EXIT_OK
    if args.action == "unpack":
        result = unpack(args.archive, args.out, expected_sha256=args.sha256)
        print(
            f"Unpacked {result.manifest.name}@{result.manifest.version} "
            f"({len(result.manifest.files)} files) to {result.directory}"
        )
        return EXIT_OK
    source = Path(args.source)
    if source.is_dir():
        directory = source
        manifest = manifest_of_directory(source)
        cleanup = None
    else:
        import tempfile

        cleanup = tempfile.TemporaryDirectory(prefix="kinforge-component-")
        directory = Path(cleanup.name) / "package"
        manifest = unpack(source, directory, expected_sha256=args.sha256).manifest
    try:
        problems = [render_diagnostic(d) for d in check_package(directory)]
    finally:
        if cleanup is not None:
            cleanup.cleanup()
    unlicensed = [] if args.allow_unlicensed else distribution_checklist(manifest)
    for item in unlicensed:
        problems.append(f"{item.path}: {item.problem}")
    for line in problems:
        print(line)
    if problems:
        return EXIT_INVALID
    print(f"{manifest.name}@{manifest.version}: ok ({len(manifest.files)} files)")
    return EXIT_OK


# --- example ---------------------------------------------------------------


def _add_example(sub) -> None:
    e = sub.add_parser(
        "example",
        help="List the packaged examples, or copy one into a directory",
        parents=[_common()],
    )
    e.add_argument(
        "name", nargs="?", help="Example to copy (omit to list them)", metavar="NAME"
    )
    e.add_argument(
        "--out", default=".", metavar="DIR", help="Target folder (default .)"
    )
    e.add_argument("--force", action="store_true", help="Overwrite existing files")
    e.set_defaults(func=_run_example)


def _run_example(args) -> int:
    from kinforge import examples

    if args.name is None:
        for name in examples.names():
            print(f"{name:24} {examples.summary(name)}")
        return EXIT_OK
    if args.name not in examples.names():
        raise UsageError(
            f"unknown example {args.name!r}; choose one of "
            f"{', '.join(examples.names())}"
        )
    for path in examples.copy(args.name, args.out, force=args.force):
        print(f"Wrote {path}")
    return EXIT_OK


# --- diff ------------------------------------------------------------------


def _non_negative(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = -1.0
    if not value >= 0:  # also rejects nan
        raise argparse.ArgumentTypeError(f"expected a number >= 0, got {text!r}")
    return value


def _add_diff(sub) -> None:
    d = sub.add_parser(
        "diff",
        help="Compare two models and report direct edits and derived motion",
        parents=[_common()],
    )
    d.add_argument("base", metavar="BASE", help="Base JSON, .urdf or .sdf file")
    d.add_argument("head", metavar="HEAD", help="Head (candidate) file, same format")
    d.add_argument(
        "--from",
        dest="source_format",
        choices=["json", "urdf", "sdf"],
        help="Input format (default: from the file suffixes, which must agree)",
    )
    d.add_argument(
        "--allow-partial",
        action="store_true",
        help="For URDF: import joints outside the subset with a warning",
    )
    d.add_argument(
        "--out", metavar="PATH", help="Also write the report to PATH (else nothing)"
    )
    d.add_argument("--format", choices=["text", "markdown", "json"], default="text")
    d.add_argument(
        "--units",
        choices=["m", "mm"],
        default="m",
        help="Length unit for text and markdown (json is always m and rad)",
    )
    defaults = Tolerance()
    d.add_argument(
        "--length-tol", type=_non_negative, default=defaults.length, metavar="M"
    )
    d.add_argument(
        "--angle-tol", type=_non_negative, default=defaults.angle, metavar="RAD"
    )
    d.add_argument(
        "--relative-tol",
        type=_non_negative,
        default=defaults.relative,
        metavar="R",
        help="Relative tolerance for the mass and inertia tensor of an inertial",
    )
    d.add_argument(
        "--fail-on",
        choices=["direct", "derived", "any"],
        default="any",
        help="Exit 4 when direct edits, derived motion or either is found",
    )
    d.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        metavar="N",
        help="Rows shown in text and markdown (json always has every record)",
    )
    d.set_defaults(func=_run_diff)


def _fails(fail_on: str, diff: DiffResult, impact: ImpactResult) -> bool:
    direct, derived = bool(diff.changes), bool(impact.impacts)
    return {"direct": direct, "derived": derived, "any": direct or derived}[fail_on]


def _diff_format(args) -> str:
    if args.source_format:
        return args.source_format
    kinds = {
        {".urdf": "urdf", ".sdf": "sdf"}.get(Path(p).suffix.lower(), "json")
        for p in (args.base, args.head)
    }
    if len(kinds) > 1:
        raise UsageError("BASE and HEAD must be the same format; pass --from")
    return kinds.pop()


def _run_diff(args) -> int:
    tolerance = Tolerance(args.length_tol, args.angle_tol, relative=args.relative_tol)
    source = _diff_format(args)
    impact: ImpactResult
    if source == "urdf":
        from kinforge.review.native import compare_urdf

        diff: DiffResult = compare_urdf(
            args.base, args.head, tolerance=tolerance, allow_partial=args.allow_partial
        )
    elif source == "sdf":
        from kinforge.review.native_sdf import compare_sdf

        diff = compare_sdf(args.base, args.head, tolerance=tolerance)
    else:
        diff = compare(args.base, args.head, tolerance)
    if source == "sdf":  # placed models: no kinematics, so no derived motion
        impact = ImpactResult(
            notes=(
                "SDF files are compared as placed models; derived motion is not computed",
            ),
            tolerance=tolerance,
        )
    else:
        impact = analyze(diff)
    if args.format == "json":
        out = render_json(diff, impact)
    elif args.format == "markdown":
        out = render_markdown(diff, impact, units=args.units, limit=args.limit)
    else:
        color = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
        out = render_diff_text(
            diff, impact, units=args.units, limit=args.limit, color=color
        )
    if args.out:
        write_artifacts({Path(args.out): out.encode("utf-8")})
    print(out, end="" if out.endswith("\n") else "\n")
    if _fails(args.fail_on, diff, impact):
        return EXIT_CHANGES
    return EXIT_PARTIAL if is_partial(diff) else EXIT_OK


# --- test ------------------------------------------------------------------


def _add_test(sub) -> None:
    t = sub.add_parser(
        "test",
        help="Run model assertion suites and report the results",
        parents=[_common()],
    )
    t.add_argument(
        "suites",
        nargs="+",
        metavar="SUITE",
        help="Assertion suite file, or a directory searched for *.tests.json",
    )
    t.add_argument("-k", dest="select", metavar="PATTERN", help="Only matching tests")
    t.add_argument("--format", choices=["text", "json"], default="text")
    t.add_argument("--junit", metavar="PATH", help="Also write a JUnit XML report")
    t.add_argument("--json", metavar="PATH", dest="json_path", help="Also write JSON")
    t.add_argument(
        "--allow-unknown",
        action="store_true",
        help="Report unknown outcomes as skipped instead of failed",
    )
    t.add_argument(
        "--allow-empty",
        action="store_true",
        help="Exit 0 when no test is collected",
    )
    t.set_defaults(func=_run_test)


def _run_test(args) -> int:
    from kinforge.assertions.report import render_json as test_json
    from kinforge.assertions.report import render_junit
    from kinforge.assertions.report import render_text as test_text
    from kinforge.assertions.runner import run_paths

    result = run_paths(
        args.suites,
        select=args.select,
        allow_unknown=args.allow_unknown,
        allow_empty=args.allow_empty,
    )
    reports = {}
    if args.json_path:
        reports[Path(args.json_path)] = test_json(result).encode("utf-8")
    if args.junit:
        reports[Path(args.junit)] = render_junit(result)
    if reports:
        write_artifacts(reports)
    out = test_json(result) if args.format == "json" else test_text(result)
    print(out, end="")
    counts = result.counts
    if counts.errors:
        return EXIT_INVALID
    if counts.tests == 0 and not args.allow_empty:
        return EXIT_NO_TESTS
    return EXIT_TESTS_FAILED if counts.failures else EXIT_OK


# --- view ------------------------------------------------------------------


def _add_view(sub) -> None:
    v = sub.add_parser(
        "view",
        help="Show a model in 3D in a browser (needs kinforge[viewer])",
        parents=[_common()],
    )
    v.add_argument("input", help="Input JSON file, or a pre-expanded .urdf file")
    v.add_argument("--port", type=int, default=8080, help="Viewer port (default 8080)")
    v.add_argument(
        "--package",
        action="append",
        default=[],
        metavar="NAME=DIR",
        help="Directory for package://NAME/ mesh URIs (repeatable)",
    )
    v.add_argument(
        "--html",
        metavar="OUT",
        default=None,
        help="Write a self-contained page to OUT instead of starting a server",
    )
    v.set_defaults(func=_run_view)


def _run_view(args) -> int:
    from kinforge.viewer import inputs, viser_app
    from kinforge.viewer.meshes import parse_packages

    try:
        packages = parse_packages(args.package)
    except ValueError as exc:
        print(f"kinforge view: error: --package {exc}", file=sys.stderr)
        return EXIT_USAGE
    if Path(args.input).suffix.lower() == ".urdf":
        view = inputs.load_urdf(args.input, packages)
        if view.skipped:
            logger.info(
                f"{view.skipped} URDF items outside Kinforge's subset were skipped"
            )
    else:
        source = Path(args.input)
        view = inputs.ViewInput(
            _compile_file(args.input), inputs.mesh_resolver(source, packages)
        )
    try:
        if args.html:
            viser_app.export_html(view.model, args.html, resolver=view.resolver)
            print(f"Wrote {args.html}")
        else:
            viser_app.serve(view.model, port=args.port, resolver=view.resolver)
    except viser_app.ViewerUnavailable as exc:
        print(exc, file=sys.stderr)
        return EXIT_USAGE
    return EXIT_OK


# --- forge -----------------------------------------------------------------


def _positive(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = -1.0
    if not value > 0:  # also rejects nan
        raise argparse.ArgumentTypeError(f"expected a number > 0, got {text!r}")
    return value


def _add_forge(sub) -> None:
    f = sub.add_parser(
        "forge",
        help="Generate a ready-to-use URDF or SDF from a mesh or a JSON model",
        parents=[_common()],
    )
    f.add_argument(
        "input",
        nargs="?",
        help="A mesh (.stl, .obj, .dae) or a Kinforge JSON document",
    )
    f.add_argument("--builtin", metavar="NAME", help="Use a mesh Kinforge generates")
    f.add_argument(
        "--list-builtin", action="store_true", help="List the generated meshes"
    )
    f.add_argument("--out", metavar="FILE", help="Output file (.urdf or .sdf)")
    f.add_argument("--format", choices=["urdf", "sdf"], default=None)
    f.add_argument("--name", help="Robot and link name (default: the file name)")
    f.add_argument("--units", choices=["m", "mm"], default="m", help="Mesh units")
    f.add_argument("--scale", type=_positive, default=1.0, help="Extra scale factor")
    weight = f.add_mutually_exclusive_group()
    weight.add_argument("--mass", type=_positive, help="Mass in kg")
    weight.add_argument("--density", type=_positive, help="Density in kg/m^3")
    f.add_argument("--collision", choices=["mesh", "box"], default="mesh")
    f.add_argument("--force", action="store_true", help="Replace differing files")
    f.add_argument(
        "--strict", action="store_true", help="Turn forge warnings into errors"
    )
    f.add_argument(
        "--view", action="store_true", help="Open the result with kinforge view"
    )
    f.add_argument("--instance", help="For a JSON input: the robot to export")
    f.set_defaults(func=_run_forge)


def _run_forge(args) -> int:
    from kinforge.forge import build, builtins
    from kinforge.forge.mass import analyse
    from kinforge.forge.mesh import MeshSupportMissing, load_mesh

    if args.list_builtin:
        for name in builtins.names():
            solid = analyse(builtins.triangles(name))
            x, y, z = solid.box.size
            print(
                f"{name:10} {x:.3f} x {y:.3f} x {z:.3f} m, {solid.volume * 1e6:.1f} cm^3  "
                f"{builtins.description(name)}"
            )
        return EXIT_OK
    if (args.input is None) == (args.builtin is None):
        raise UsageError("give a mesh or JSON file, or --builtin NAME, but not both")
    if args.out is None:
        raise UsageError("--out FILE is required")
    out = Path(args.out)
    fmt = args.format or out.suffix.lstrip(".").lower()
    if fmt not in ("urdf", "sdf"):
        raise UsageError("give the output a .urdf or .sdf name, or pass --format")
    if args.view and fmt != "urdf":
        raise UsageError("--view needs URDF output")

    if args.input is not None and Path(args.input).suffix.lower() == ".json":
        build_args = argparse.Namespace(
            input=args.input,
            out=args.out,
            format=fmt,
            strict=args.strict,
            allow=[],
            instance=args.instance,
        )
        status = _run_build(build_args)
        return status if status != EXIT_OK or not args.view else _forge_view(out)

    if args.builtin is not None:
        if args.builtin not in builtins.names():
            raise UsageError(
                f"unknown builtin {args.builtin!r}; choose one of "
                f"{', '.join(builtins.names())}"
            )
        triangles, data = builtins.triangles(args.builtin), builtins.stl_bytes(
            args.builtin
        )
        file_unit = 1.0
        stem, suffix = args.builtin, ".stl"
    else:
        try:
            loaded = load_mesh(args.input)
        except MeshSupportMissing as exc:
            print(exc, file=sys.stderr)
            return EXIT_USAGE
        triangles, data, file_unit = loaded.triangles, loaded.data, loaded.file_unit
        stem, suffix = Path(args.input).stem, Path(args.input).suffix.lower()
    name = build.safe_name(args.name or stem)
    forged = build.plan(
        triangles,
        data,
        out=out,
        name=name,
        mesh_name=f"{build.safe_name(stem)}{suffix}",
        fmt=fmt,
        units=args.units,
        scale=args.scale,
        file_unit=file_unit,
        mass=args.mass,
        density=args.density,
        collision=args.collision,
        strict=args.strict,
    )
    for note in forged.diagnostics:
        print(render_diagnostic(note), file=sys.stderr)
    build.write(forged, fmt, force=args.force)
    print(f"Wrote {out} and {forged.mesh_uri}; mass {forged.mass:.6g} kg")
    return _forge_view(out) if args.view else EXIT_OK


def _forge_view(out: Path) -> int:
    from kinforge.viewer import inputs, viser_app

    view = inputs.load_urdf(out, {})
    try:
        viser_app.serve(view.model, resolver=view.resolver)
    except viser_app.ViewerUnavailable as exc:
        print(exc, file=sys.stderr)
        return EXIT_USAGE
    return EXIT_OK


# --- completion ------------------------------------------------------------


def _add_completion(sub) -> None:
    comp = sub.add_parser(
        "completion",
        help="Show shell completion setup instructions",
        parents=[_common()],
    )
    comp.add_argument(
        "--shell",
        choices=list(_SHELLS),
        default=None,
        help="Shell type (auto-detected from $SHELL if not specified)",
    )
    comp.set_defaults(func=_run_completion)


def _detect_shell() -> str:
    name = Path(os.environ.get("SHELL", "")).name
    return name if name in _SHELLS else "bash"


def _run_completion(args) -> int:
    shell = args.shell or _detect_shell()
    if argcomplete is None:
        print('# argcomplete is not installed. Run: pip install "kinforge[completion]"')
    rc = "~/.zshrc" if shell == "zsh" else "~/.bashrc"
    print(f"# Kinforge shell completion ({shell}). Add these lines to {rc}:")
    if shell == "zsh":
        print("autoload -U bashcompinit && bashcompinit")
    print('eval "$(register-python-argcomplete kinforge)"')
    return EXIT_OK


# --- migrate ----------------------------------------------------------------


def _add_migrate(sub) -> None:
    m = sub.add_parser(
        "migrate", help="Migrate a JSON model to schema 1.0", parents=[_common()]
    )
    m.add_argument("input", metavar="FILE", help="Input JSON file")
    m.add_argument(
        "--to",
        default=None,
        help="Target schema version. Default: 1.0, and a file already at 1.0 or "
        "newer is left alone ('nothing to migrate', exit 0). Naming the version "
        "the file already has is refused (KF116)",
    )
    destination = m.add_mutually_exclusive_group()
    destination.add_argument("--out", metavar="OUT", help="Write to a separate file")
    destination.add_argument(
        "--in-place", action="store_true", help="Replace the input file"
    )
    m.add_argument(
        "--check",
        action="store_true",
        help="Exit 1 if migration is needed (or the request is refused), without writing",
    )
    m.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Format of the migration report on stderr",
    )
    m.set_defaults(func=_run_migrate)


def _run_migrate(args) -> int:
    import json
    from dataclasses import asdict

    from kinforge.migrate import DEFAULT_TARGET, migrate_file

    source = Path(args.input)
    try:
        if args.to is None:
            document = api.load(source)  # validates the source either way
            if document.version != "0.1":
                api.compile(document)
                if args.format == "json":
                    print("[]", file=sys.stderr)
                else:
                    print(
                        f"Nothing to migrate: {source} is already at schema "
                        f"version {document.version}.",
                        file=sys.stderr,
                    )
                return EXIT_OK
        payload, changes = migrate_file(source, args.to or DEFAULT_TARGET)
        if not args.check:
            data = payload.encode("utf-8")
            if args.in_place:
                write_artifacts({source: data})
            elif args.out is not None:
                write_artifacts({Path(args.out): data}, source=source)
            else:
                sys.stdout.write(payload)
    except KinforgeError as exc:
        if args.format != "json":
            raise
        report = (
            exc.to_json() if exc.diagnostics else json.dumps([{"message": str(exc)}])
        )
        print(report, file=sys.stderr)
        return EXIT_INVALID

    if args.format == "json":
        print(json.dumps([asdict(change) for change in changes]), file=sys.stderr)
    else:
        for change in changes:
            print(
                f"{change.pointer}: {change.before!r} → {change.after!r}",
                file=sys.stderr,
            )
    return EXIT_INVALID if args.check else EXIT_OK


# --- lint ------------------------------------------------------------------


def _add_lint(sub) -> None:
    lint = sub.add_parser(
        "lint",
        help="Report advisory findings on a valid model without writing files",
        parents=[_common()],
    )
    lint.add_argument("input", help="Input JSON file")
    lint.add_argument("--config", help="JSON file with lint rules and suppressions")
    lint.add_argument("--format", choices=["text", "json"], default="text")
    lint.add_argument(
        "--warnings-as-errors",
        action="store_true",
        help="Exit 1 for warnings as well as errors",
    )
    lint.set_defaults(func=_run_lint)


def _run_lint(args) -> int:
    config = load_lint_config(args.config) if args.config else None
    report = run_rules(_compile_file(args.input), config)
    if args.format == "json":
        print(report.to_json())
    else:
        for finding in report.findings:
            print(render_diagnostic(finding))
        print(
            f"{report.rules_evaluated} rules evaluated, "
            f"{len(report.findings)} findings"
        )
    failing = ("error", "warning") if args.warnings_as_errors else ("error",)
    return (
        EXIT_INVALID if any(f.severity in failing for f in report.findings) else EXIT_OK
    )


# --- plumbing --------------------------------------------------------------

SUBCOMMANDS: Sequence[Callable] = (
    _add_build,
    _add_validate,
    _add_check,
    _add_test,
    _add_inspect,
    _add_init,
    _add_example,
    _add_lock,
    _add_component,
    _add_diff,
    _add_view,
    _add_forge,
    _add_completion,
    _add_migrate,
    _add_lint,
)


def _common() -> argparse.ArgumentParser:
    """Options accepted both before and after the subcommand."""
    c = argparse.ArgumentParser(add_help=False)
    c.add_argument(
        "--debug",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Show tracebacks for internal errors (or set KINFORGE_DEBUG=1)",
    )
    return c


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="kinforge")
    p.add_argument(
        "--debug",
        action="store_true",
        help="Show tracebacks for internal errors (or set KINFORGE_DEBUG=1)",
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    for add in SUBCOMMANDS:
        add(sub)
    return p


def main(argv=None) -> int:
    p = _build_parser()
    if argcomplete:
        argcomplete.autocomplete(p)
    args = p.parse_args(argv)

    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        return args.func(args)
    except UsageError as e:
        logger.error(f"kinforge: error: {e}")
        return EXIT_USAGE
    except KinforgeError as e:
        # The compiler wraps user-input ValueErrors, so a bare one is a bug.
        logger.error(f"❌ {e}")
        return EXIT_INVALID
    except Exception as e:  # noqa: BLE001 - last-resort boundary
        if args.debug or os.environ.get("KINFORGE_DEBUG") == "1":
            logger.error(traceback.format_exc().rstrip())
        else:
            logger.error(
                f"internal error: {type(e).__name__}: {e} "
                "(rerun with --debug for a traceback)"
            )
        return EXIT_INTERNAL
    finally:
        logger.removeHandler(handler)


if __name__ == "__main__":
    raise SystemExit(main())
