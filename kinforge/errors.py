"""Public error types and stable, machine-readable diagnostic records."""

import json
import re
from dataclasses import asdict, dataclass
from typing import Literal


def pointer(*parts: str | int) -> str:
    """Build an RFC 6901 JSON pointer, including the empty root pointer."""
    return "".join("/" + str(p).replace("~", "~0").replace("/", "~1") for p in parts)


@dataclass(frozen=True, order=True)
class Diagnostic:
    pointer: str
    code: str
    message: str
    related: tuple[str, ...] = ()
    remedy: str = ""
    severity: Literal["error", "warning"] = "error"


def render_text(item: Diagnostic) -> str:
    line = f"{item.severity} {item.code} {item.pointer or '<root>'}: {item.message}"
    if item.related:
        line += f" (see {', '.join(item.related)})"
    if item.remedy:
        line += f". {item.remedy}"
    return line


MAX_DIAGNOSTICS = 100
_OMITTED = re.compile(r"^(\d+) more diagnostics omitted")


class KinforgeError(Exception):
    """Base class for all Kinforge errors.

    An error keeps at most ``MAX_DIAGNOSTICS`` diagnostics, in sorted order. When
    there are more, one final KF100 record says how many were left out, so a
    model with a hundred thousand faults neither floods the terminal nor
    exhausts memory in the message. Wrapping an error that is already capped
    keeps one KF100 record and adds its count to the new omissions.
    """

    def __init__(self, *args: object, diagnostics: tuple[Diagnostic, ...] = ()):
        kept = sorted(d for d in diagnostics if d.code != "KF100")
        omitted = 0
        for marker in diagnostics:
            found = _OMITTED.match(marker.message) if marker.code == "KF100" else None
            omitted += int(found.group(1)) if found else 0
        if len(kept) > MAX_DIAGNOSTICS:
            omitted += len(kept) - MAX_DIAGNOSTICS
            kept = kept[:MAX_DIAGNOSTICS]
        if omitted:
            kept.append(
                Diagnostic(
                    "",
                    "KF100",
                    f"{omitted} more diagnostics omitted; the first "
                    f"{MAX_DIAGNOSTICS} are shown",
                    remedy="Fix these and run the command again.",
                )
            )
        self.diagnostics = tuple(kept)
        if self.diagnostics:
            args = ("\n".join(map(render_text, self.diagnostics)),)
        super().__init__(*args)

    def to_json(self) -> str:
        return json.dumps([asdict(d) for d in self.diagnostics], sort_keys=True)


class SchemaValidationError(KinforgeError):
    pass


class CompileError(KinforgeError, ValueError):
    pass


class ExportError(KinforgeError):
    pass
