import argparse
import sys

from kinforge.compiler import compile_v0
from kinforge.errors import KinforgeError
from kinforge.exporters.sdf import export_sdf
from kinforge.parser.loader import load_document


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="kinforge")
    sub = parser.add_subparsers(dest="cmd", required=True)

    build = sub.add_parser("build", help="Build model from JSON")
    build.add_argument("input", help="Input JSON file")
    build.add_argument("--out", required=True, help="Output SDF file")

    args = parser.parse_args(argv)

    try:
        doc = load_document(args.input)
        model = compile_v0(doc)
        export_sdf(model, args.out)
        print(f"✔ Wrote {args.out}")
        return 0
    except KinforgeError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
