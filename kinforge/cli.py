# PYTHON_ARGCOMPLETE_OK
import argparse
import logging
import sys
from logging import getLogger
from pathlib import Path

try:
    import argcomplete
except ImportError:
    argcomplete = None

from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import KinforgeError
from kinforge.exporters.artifacts import state_bytes, write_artifacts
from kinforge.exporters.sdf import render_sdf
from kinforge.exporters.urdf import render_urdf
from kinforge.parser.loader import load_document

logger = getLogger(__name__)
logger.setLevel(logging.DEBUG)
logger.addHandler(logging.StreamHandler(sys.stdout))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="kinforge")
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="Build model from JSON")
    b.add_argument("input", help="Input JSON file")
    b.add_argument("--out", required=True, help="Output file (.sdf or .urdf)")
    b.add_argument("--format", choices=["sdf", "urdf"], default=None)

    comp = sub.add_parser("completion", help="Show shell completion setup instructions")
    comp.add_argument(
        "--shell",
        choices=["bash", "zsh"],
        default=None,
        help="Shell type (auto-detected if not specified)",
    )

    if argcomplete:
        argcomplete.autocomplete(p)

    args = p.parse_args(argv)

    try:
        doc = load_document(args.input)

        if getattr(doc, "version", None) == "1.0":
            logger.info("Compiling v1 document")
            compiled = compile_v1(doc)  # type: ignore[arg-type]
        else:
            logger.info("Compiling v0 document")
            compiled = compile_v0(doc)  # type: ignore[arg-type]

        out = Path(args.out)
        fmt = args.format or out.suffix.lstrip(".").lower()
        if fmt == "sdf":
            xml = render_sdf(compiled)
        elif fmt == "urdf":
            xml = render_urdf(compiled, robot_name=out.stem)
        else:
            raise KinforgeError(f"Unknown output format {fmt!r}")

        files = {}
        for name, inst in sorted(compiled.instances.items()):
            if inst.initial_joints:
                sidecar = out.with_suffix(f".{name}.joint_states.json")
                files[sidecar] = state_bytes(inst.initial_joints)
        files[out] = xml
        write_artifacts(files, source=Path(args.input))

        logger.info(f"✔ Wrote {out}")
        return 0

    except (KinforgeError, ValueError) as e:
        logger.error(f"❌ {e}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
