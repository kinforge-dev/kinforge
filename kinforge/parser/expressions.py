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
Operands are typed by the parameter kinds (length, angle, integer): ``add`` and ``sub``
need equal kinds, a length times or over a dimensionless value stays a length, a length
over a length is dimensionless, and a length times a length is rejected. A plain number
is a *literal*, which adopts the kind of its neighbour (like the ``offset`` of a
reference). See docs/design/components.md.
"""

from __future__ import annotations

import math
from typing import Any, List, Mapping, Optional, Sequence

MAX_DEPTH = 8
MAX_NODES = 64
_EVAL_DEPTH = 32  # evaluation tolerates the one level repeat offsets may add

OPERATORS = {"add": 2, "sub": 2, "mul": 2, "div": 2, "neg": 1}
COMPARISONS = {"ge": ">=", "gt": ">", "le": "<=", "lt": "<"}
_SYMBOL = {"add": "+", "sub": "-", "mul": "*", "div": "/"}
_DIMENSIONLESS = ("literal", "scalar", "integer")
_PARAMETER_KINDS = {"length": "length", "angle": "angle", "integer": "integer"}

KIND_NAMES = {
    "literal": "a plain number",
    "scalar": "a dimensionless value",
    "integer": "an integer",
    "length": "a length",
    "angle": "an angle",
}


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


def result_kind(node: Any, parameters: Mapping[str, Any]) -> str:
    """The kind of an expression, or ``ValueError`` naming the first problem.

    ``parameters`` maps a name to an object with a ``type`` (a ``ParameterDef``).
    """
    problem = _bounds(node)
    if problem:
        raise ValueError(problem)
    return _kind(node, parameters)


def _kind(node: Any, parameters: Mapping[str, Any]) -> str:
    if is_number(node):
        return "literal"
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
    kinds = [_kind(arg, parameters) for arg in args]
    return _combine(op, kinds)


def _reference_kind(node: Mapping[str, Any], parameters: Mapping[str, Any]) -> str:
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
    return _PARAMETER_KINDS[declared]


def _combine(op: str, kinds: List[str]) -> str:
    if op == "neg":
        return kinds[0]
    a, b = kinds
    if op in ("add", "sub"):
        if a == b:
            return a
        if a == "literal":
            return b
        if b == "literal":
            return a
        raise ValueError(f"cannot {op} {KIND_NAMES[a]} and {KIND_NAMES[b]}")
    a_free, b_free = a in _DIMENSIONLESS, b in _DIMENSIONLESS
    if op == "mul":
        if a_free and b_free:
            return _free_product(a, b)
        if a_free:
            return b
        if b_free:
            return a
        raise ValueError(f"cannot multiply {KIND_NAMES[a]} by {KIND_NAMES[b]}")
    # div
    if b_free:
        return "scalar" if a_free else a
    if a == b:
        return "scalar"
    raise ValueError(f"cannot divide {KIND_NAMES[a]} by {KIND_NAMES[b]}")


def _free_product(a: str, b: str) -> str:
    if a == b == "literal":
        return "literal"
    if "scalar" in (a, b):
        return "scalar"
    return "integer"


def accepts(kind: str, expected: str) -> bool:
    """Whether a value of ``kind`` may stand where ``expected`` is required."""
    return kind == expected or kind == "literal"


def problem(node: Any, parameters: Mapping[str, Any], expected: str) -> Optional[str]:
    """A message when ``node`` is malformed or has the wrong kind for ``expected``."""
    try:
        kind = result_kind(node, parameters)
    except ValueError as exc:
        return str(exc)
    if not accepts(kind, expected):
        return f"this position takes {KIND_NAMES[expected]}, the expression is " + (
            KIND_NAMES[kind]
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
