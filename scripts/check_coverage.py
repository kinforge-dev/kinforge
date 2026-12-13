"""Check statement and branch coverage separately using coverage.py JSON."""

import json
import sys
from pathlib import Path

if __name__ == "__main__":
    totals = json.loads(Path(sys.argv[1]).read_text())["totals"]
    failed = []
    for metric, hits, count, floor in (
        ("statements", "covered_lines", "num_statements", 94),
        ("branches", "covered_branches", "num_branches", 82),
    ):
        covered, total = totals[hits], totals[count]
        if total <= 0:
            sys.exit(f"No {metric} measured")
        print(f"{metric}: {covered}/{total} ({covered / total:.2%}), minimum {floor}%")
        if covered * 100 < total * floor:
            failed.append(metric)
    if failed:
        sys.exit("Coverage below minimum for " + ", ".join(failed))
