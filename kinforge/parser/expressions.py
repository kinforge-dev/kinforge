"""A small closed expression layer for component files.

A numeric position, a repeat ``count`` or ``spacing`` and a constraint operand may be
an expression: a tree of numbers, parameter references and the operators ``add``,
``sub``, ``mul``, ``div`` and ``neg``::

    {"op": "div", "args": [
        {"op": "sub", "args": [{"param": "length"},
                               {"op": "mul", "args": [2, {"param": "end_margin"}]}]},
        {"op": "sub", "args": [{"param": "roller_count"}, 1]}]}

It is data, not code: there are no variables, loops, functions, conditionals or
strings, the size and depth are capped, and every result is checked to be finite.
Operands are typed by dimensional analysis over length, mass and angle: ``add`` and
``sub`` need equal dimensions, ``mul`` and ``div`` add and subtract them (a density times
a radius squared times a length is a mass), and a position takes the dimensions it is
documented to take (a mass, a moment of inertia, a length, an angle, an integer count). A
plain number is a *literal*, which adopts the kind of its neighbour (like the ``offset``
of a reference). See docs/design/components.md.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

MAX_DEPTH = 8
MAX_NODES = 64
_EVAL_DEPTH = 32  # evaluation tolerates the one level repeat offsets may add

OPERATORS = {"add": 2, "sub": 2, "mul": 2, "div": 2, "neg": 1}
COMPARISONS = {"ge": ">=", "gt": ">", "le": "<=", "lt": "<"}
_SYMBOL = {"add": "+", "sub": "-", "mul": "*", "div": "/"}


@dataclass(frozen=True)
class Kind:
    """What a value measures: exponents of length, mass and angle.

    ``literal`` is a plain number, which adopts the kind of its neighbour;
    ``integral`` marks an integer parameter (the only thing a repeat count accepts).
    """

    length: int = 0
    mass: int = 0
    angle: int = 0
    integral: bool = False
    literal: bool = False

    @property
    def dimensions(self) -> Tuple[int, int, int]:
        return (self.length, self.mass, self.angle)

    @property
    def dimensionless(self) -> bool:
        return self.dimensions == (0, 0, 0)


KINDS: Dict[str, Kind] = {
    "literal": Kind(literal=True),
    "scalar": Kind(),
    "integer": Kind(integral=True),
    "length": Kind(length=1),
    "angle": Kind(angle=1),
    "mass": Kind(mass=1),
    "density": Kind(length=-3, mass=1),
    "inertia": Kind(length=2, mass=1),
}
_NAMED = {
    (1, 0, 0): "a length",
    (0, 0, 1): "an angle",
    (0, 1, 0): "a mass",
    (-3, 1, 0): "a density",
    (2, 1, 0): "a moment of inertia",
    (2, 0, 0): "an area",
    (3, 0, 0): "a volume",
}
_PARAMETER_KINDS = {
    "length": "length",
    "angle": "angle",
    "integer": "integer",
    "mass": "mass",
    "density": "density",
}


def describe(kind: Kind) -> str:
    """Words for a kind in messages: ``a length``, ``an integer``, ``kg*m^2``."""
    if kind.literal:
        return "a plain number"
    if kind.integral:
        return "an integer"
    if kind.dimensionless:
        return "a dimensionless value"
    if kind.dimensions in _NAMED:
        return _NAMED[kind.dimensions]
    parts = [
        f"{unit}^{power}" if power != 1 else unit
        for unit, power in (("m", kind.length), ("kg", kind.mass), ("rad", kind.angle))
        if power
    ]
    return "a quantity in " + "*".join(parts)


class ExprError(Exception):
    """An evaluation failure: division by zero or a non-finite result."""

    def __init__(self, message: str, params: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.message = message
        self.params = tuple(params)


def short(value: object, width: int = 40) -> str:
    """``repr`` cut to ``width`` so a hostile value cannot flood a message."""
    text = repr(value)
    return text if len(text) <= width else text[: width - 1] + "…"


def is_number(value: object) -> bool:
    """A finite JSON number; a boolean is never a number, nor is an int too large."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def is_expression(node: object) -> bool:
    return isinstance(node, dict) and "op" in node


def _is_reference(node: object) -> bool:
    return isinstance(node, dict) and "param" in node


# --- static checks ----------------------------------------------------------------


def _bounds(node: Any) -> Optional[str]:
    """Depth and size, checked iteratively so a hostile tree cannot recurse."""
    stack = [(node, 1)]
    count = 0
    while stack:
        item, depth = stack.pop()
        count += 1
        if depth > MAX_DEPTH:
            return f"an expression may nest at most {MAX_DEPTH} levels"
        if count > MAX_NODES:
            return f"an expression may have at most {MAX_NODES} parts"
        if is_expression(item):
            args = item.get("args")
            if isinstance(args, list):
                stack.extend((arg, depth + 1) for arg in args)
    return None


def result_kind(node: Any, parameters: Mapping[str, Any]) -> Kind:
    """The kind of an expression, or ``ValueError`` naming the first problem.

    ``parameters`` maps a name to an object with a ``type`` (a ``ParameterDef``).
    """
    problem = _bounds(node)
    if problem:
        raise ValueError(problem)
    return _kind(node, parameters)


def _kind(node: Any, parameters: Mapping[str, Any]) -> Kind:
    if is_number(node):
        return KINDS["literal"]
    if _is_reference(node):
        return _reference_kind(node, parameters)
    if not is_expression(node):
        raise ValueError(
            f"an operand is a number, a parameter reference or an operator, got {short(node)}"
        )
    extra = set(node) - {"op", "args"}
    op = node.get("op")
    if extra or "args" not in node:
        raise ValueError("an operator node has exactly 'op' and 'args'")
    if op not in OPERATORS:
        raise ValueError(
            f"unknown operator {op!r}; the operators are {', '.join(sorted(OPERATORS))}"
        )
    args = node["args"]
    if not isinstance(args, list) or len(args) != OPERATORS[op]:
        raise ValueError(f"{op} takes {OPERATORS[op]} argument(s)")
    return _combine(op, [_kind(arg, parameters) for arg in args])


def _reference_kind(node: Mapping[str, Any], parameters: Mapping[str, Any]) -> Kind:
    extra = set(node) - {"param", "scale", "offset"}
    if extra:
        raise ValueError(
            f"a parameter reference allows param, scale and offset, not {sorted(extra)}"
        )
    name = node["param"]
    if not isinstance(name, str) or name not in parameters:
        raise ValueError(f"reference to undeclared parameter {name!r}")
    for key in ("scale", "offset"):
        if key in node and not is_number(node[key]):
            raise ValueError(f"reference {key} must be a finite number")
    declared = parameters[name].type
    if declared not in _PARAMETER_KINDS:
        raise ValueError(f"parameter {name!r} is a {declared} and has no numeric value")
    return KINDS[_PARAMETER_KINDS[declared]]


def _combine(op: str, kinds: List[Kind]) -> Kind:
    if op == "neg":
        return kinds[0]
    a, b = kinds
    if op in ("add", "sub"):
        if a.literal and b.literal:
            return a
        if a.literal:
            return b
        if b.literal:
            return a
        if a.dimensions != b.dimensions:
            raise ValueError(f"cannot {op} {describe(a)} and {describe(b)}")
        return replace(a, integral=a.integral and b.integral)
    if a.literal and b.literal:
        return a
    if op == "mul":
        if a.literal:
            return b
        if b.literal:
            return a
        return Kind(
            a.length + b.length,
            a.mass + b.mass,
            a.angle + b.angle,
            integral=a.integral and b.integral,
        )
    # div: a literal divisor leaves the kind, but the quotient is not an integer
    if b.literal:
        return replace(a, integral=False)
    if a.literal:
        return Kind(-b.length, -b.mass, -b.angle)
    return Kind(a.length - b.length, a.mass - b.mass, a.angle - b.angle)


def accepts(kind: Kind, expected: Kind) -> bool:
    """Whether a value of ``kind`` may stand where ``expected`` is required."""
    if kind.literal:
        return True
    if expected.integral:
        return kind.integral
    return kind.dimensions == expected.dimensions


def compatible(a: Kind, b: Kind) -> bool:
    """Whether two kinds can be compared by a constraint."""
    return a.literal or b.literal or a.dimensions == b.dimensions


def problem(node: Any, parameters: Mapping[str, Any], expected: str) -> Optional[str]:
    """A message when ``node`` is malformed or has the wrong kind for ``expected``."""
    try:
        kind = result_kind(node, parameters)
    except ValueError as exc:
        return str(exc)
    want = KINDS[expected]
    if not accepts(kind, want):
        return (
            f"this position takes {describe(want)}, the expression is {describe(kind)}"
        )
    return None


def parameters_in(node: Any) -> List[str]:
    """Names of the parameters an expression reads, in first-use order."""
    found: List[str] = []
    stack = [node]
    while stack:
        item = stack.pop()
        if _is_reference(item):
            name = item["param"]
            if isinstance(name, str) and name not in found:
                found.append(name)
        elif is_expression(item) and isinstance(item.get("args"), list):
            stack.extend(reversed(item["args"]))
    return found


# --- evaluation -------------------------------------------------------------------


def evaluate(node: Any, values: Mapping[str, Any], _depth: int = 0) -> float:
    """The value of a number, reference or expression; ``ExprError`` when not finite.

    It raises nothing else: a malformed node, a number too large for a float and a
    non-finite literal (a repeat offset that overflowed) are ``ExprError`` too.
    """
    if _depth > _EVAL_DEPTH:
        raise ExprError("expression nests too deeply")
    if is_number(node):
        return float(node)
    if isinstance(node, (int, float)) and not isinstance(node, bool):
        raise ExprError(f"{short(node)} is not a finite number")
    if _is_reference(node):
        try:
            result = float(values[node["param"]]) * node.get("scale", 1) + node.get(
                "offset", 0
            )
        except (OverflowError, KeyError, TypeError, ValueError):
            raise ExprError(
                f"the value of {node.get('param')!r} cannot be used as a number",
                parameters_in(node),
            ) from None
        return _finite(result, node)
    if not is_expression(node):
        raise ExprError("an operand is not a number, a reference or an operator")
    op, args = node["op"], node.get("args")
    if op not in OPERATORS or not isinstance(args, list) or len(args) != OPERATORS[op]:
        raise ExprError("malformed operator node")
    operands = [evaluate(arg, values, _depth + 1) for arg in args]
    if op == "neg":
        result = -operands[0]
    elif op == "add":
        result = operands[0] + operands[1]
    elif op == "sub":
        result = operands[0] - operands[1]
    elif op == "mul":
        result = operands[0] * operands[1]
    else:
        if operands[1] == 0:
            raise ExprError(f"division by zero in {render(node)}", parameters_in(node))
        result = operands[0] / operands[1]
    return _finite(result, node)


def _finite(result: float, node: Any) -> float:
    if not math.isfinite(result):
        raise ExprError(f"{render(node)} is not a finite number", parameters_in(node))
    return result


def render(node: Any) -> str:
    """Infix text for messages, such as ``(length - 2 * end_margin) / (count - 1)``."""
    if is_number(node):
        return f"{node:g}"
    if _is_reference(node):
        text = str(node["param"])
        if node.get("scale", 1) != 1:
            text = f"{node['scale']:g} * {text}"
        if node.get("offset", 0):
            sign = "+" if node["offset"] > 0 else "-"
            text = f"{text} {sign} {abs(node['offset']):g}"
        return text
    if not is_expression(node):
        return repr(node)
    op, args = node["op"], node["args"]
    if op == "neg":
        return f"-{_wrap(args[0])}"
    return f"{_wrap(args[0])} {_SYMBOL[op]} {_wrap(args[1])}"


def _wrap(node: Any) -> str:
    text = render(node)
    simple = is_number(node) or (_is_reference(node) and " " not in text)
    return text if simple else f"({text})"
