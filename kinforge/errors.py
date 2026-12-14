"""Public error types and stable, machine-readable diagnostic records."""

import json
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


MAX_DIAGNOSTICS = 100  # Limits.max_diagnostics; errors.py cannot import limits


class KinforgeError(Exception):
    """Base class for all Kinforge errors.

    An error keeps at most ``MAX_DIAGNOSTICS`` diagnostics, in sorted order. When
    there are more, one final KF100 record says how many were left out, so a
    model with a hundred thousand faults neither floods the terminal nor
    exhausts memory in the message.
    """

    def __init__(self, *args: object, diagnostics: tuple[Diagnostic, ...] = ()):
        kept = sorted(diagnostics)
        if len(kept) > MAX_DIAGNOSTICS:
            omitted = len(kept) - MAX_DIAGNOSTICS
            kept = kept[:MAX_DIAGNOSTICS]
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
