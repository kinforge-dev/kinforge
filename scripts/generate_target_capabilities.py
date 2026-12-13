"""Write docs/target-capabilities.md from the capability table."""

from pathlib import Path

from kinforge.exporters.capabilities import capabilities_markdown

TARGET = Path(__file__).resolve().parent.parent / "docs" / "target-capabilities.md"

if __name__ == "__main__":
    TARGET.write_text(capabilities_markdown(), encoding="utf-8")
