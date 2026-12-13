"""Translate Pydantic errors without parsing formatted exception strings."""

from pydantic import ValidationError

from kinforge.errors import Diagnostic, pointer
from kinforge.model.numeric import AxisError


class ReferenceIssues(ValueError):
    """Carry exact field locations through a document-level model validator."""

    def __init__(self, issues: list[Diagnostic]):
        self.issues = issues
        super().__init__("; ".join(item.message for item in issues))


def validation_diagnostics(error: ValidationError) -> tuple[Diagnostic, ...]:
    records = []
    for detail in error.errors(include_input=False, include_url=False):
        cause = detail.get("ctx", {}).get("error")
        if isinstance(cause, ReferenceIssues):
            records.extend(cause.issues)
        else:
            remedy = cause.remedy if isinstance(cause, AxisError) else ""
            records.append(
                Diagnostic(
                    pointer(*detail["loc"]), "KF103", detail["msg"], remedy=remedy
                )
            )
    return tuple(records)
