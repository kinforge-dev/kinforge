"""Regenerate the assertion JSON Schema from the Pydantic models."""

import json
from pathlib import Path

from kinforge.assertions.document import json_schema


def main() -> None:
    """Write the checked-in schema from the repository root."""
    path = Path("kinforge/schema/test-v1.json")
    path.write_bytes(
        (json.dumps(json_schema(), indent=2, sort_keys=True) + "\n").encode("utf-8")
    )


if __name__ == "__main__":
    main()
