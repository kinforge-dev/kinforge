"""Resource limits for reading and compiling untrusted input.

Every limit has a default that suits ordinary models and is documented in
docs/limits.md. A caller that knows its inputs can pass its own ``Limits`` to
``load_document``, ``compile`` and the other entry points that take ``limits=``.
"""

from __future__ import annotations

from dataclasses import dataclass, fields

from kinforge.errors import MAX_DIAGNOSTICS


@dataclass(frozen=True)
class Limits:
    """Upper bounds on one input. A value is the largest accepted."""

    max_input_bytes: int = 16 * 1024 * 1024
    """Size of a JSON file, checked before it is read."""
    max_depth: int = 64
    """Nesting of JSON objects and arrays."""
    max_int_digits: int = 4300
    """Digits of an integer literal (Python's own default limit)."""
    max_array_items: int = 100_000
    """Items in one JSON array."""
    max_instances: int = 10_000
    """Placements after ``repeat`` and components have expanded."""
    max_entities: int = 1_000_000
    """Bodies, joints and frames in the compiled model, counted before it is built."""
    max_diagnostics: int = MAX_DIAGNOSTICS
    """Diagnostics kept in one error; the rest are counted in a final KF100 record.

    Errors apply ``kinforge.errors.MAX_DIAGNOSTICS``; this field records it.
    """

    def __post_init__(self) -> None:
        for field in fields(self):
            value = getattr(self, field.name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{field.name} must be a positive integer")


DEFAULT_LIMITS = Limits()

__all__ = ["DEFAULT_LIMITS", "Limits"]
