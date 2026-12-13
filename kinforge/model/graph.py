from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from typing import Iterator

from .body import Body
from .joint import Joint


@dataclass
class KinematicGraph:
    """A directed forest of bodies connected by parent-to-child joints."""

    bodies: dict[str, Body]
    joints: dict[str, Joint]

    def validate(self) -> None:
        """Check references and tree edges in O(bodies + joints) time and space."""
        outgoing: dict[str, list[Joint]] = {name: [] for name in self.bodies}
        incoming: dict[str, Joint] = {}
        for joint in self.joints.values():
            if joint.parent not in self.bodies:
                raise ValueError(
                    f"Joint {joint.name!r} references unknown parent body {joint.parent!r}"
                )
            if joint.child not in self.bodies:
                raise ValueError(
                    f"Joint {joint.name!r} references unknown child body {joint.child!r}"
                )
            previous = incoming.get(joint.child)
            if previous is not None:
                if previous.parent == joint.parent:
                    raise ValueError(
                        f"Duplicate edge {joint.parent!r} -> {joint.child!r} "
                        f"via joints {previous.name!r} and {joint.name!r}"
                    )
                raise ValueError(
                    f"Multiple parents for {joint.child!r}: "
                    f"{previous.parent!r} via {previous.name!r} and "
                    f"{joint.parent!r} via {joint.name!r}"
                )
            incoming[joint.child] = joint
            outgoing[joint.parent].append(joint)

        _validate_no_cycles(outgoing)

    @cached_property
    def children(self) -> dict[str, list[tuple[str, Joint]]]:
        """Map each body to its (joint key, joint) edges in declaration order.

        The index is built once per graph, so build a new graph after
        changing ``bodies`` or ``joints``.
        """
        index: dict[str, list[tuple[str, Joint]]] = {name: [] for name in self.bodies}
        for key, joint in self.joints.items():
            index.setdefault(joint.parent, []).append((key, joint))
        return index

    def descendants(self, body: str) -> list[str]:
        """Return the bodies below ``body`` in pre-order, parents first.

        ``body`` itself is not included. Call ``validate`` first: on a graph
        with a cycle the walk would not end.
        """
        found: list[str] = []
        pending = [child.child for _, child in reversed(self.children.get(body, []))]
        while pending:
            name = pending.pop()
            found.append(name)
            pending.extend(j.child for _, j in reversed(self.children.get(name, [])))
        return found

    def roots(self) -> list[str]:
        """Return bodies with no incoming joints in declaration order."""
        incoming = {joint.child for joint in self.joints.values()}
        return [name for name in self.bodies if name not in incoming]

    def require_single_root(self) -> str:
        """Require a valid, connected tree for single-robot targets."""
        self.validate()
        roots = self.roots()
        if len(roots) != 1:
            raise ValueError(
                f"Expected exactly one root body, found {len(roots)}: {roots}"
            )
        return roots[0]


def _validate_no_cycles(outgoing: dict[str, list[Joint]]) -> None:
    """Visit every component, including those without an in-degree-zero vertex."""
    finished: set[str] = set()
    for start in outgoing:
        if start in finished:
            continue
        active = {start: 0}
        stack: list[tuple[str, Iterator[Joint]]] = [(start, iter(outgoing[start]))]
        path: list[Joint] = []
        while stack:
            body, edges = stack[-1]
            edge = next(edges, None)
            if edge is None:
                finished.add(body)
                del active[body]
                stack.pop()
                if path:
                    path.pop()
                continue
            if edge.child in active:
                cycle = path[active[edge.child] :] + [edge]
                witness = edge.child + "".join(
                    f" -[{joint.name}]-> {joint.child}" for joint in cycle
                )
                raise ValueError(f"Cycle detected in kinematic graph: {witness}")
            if edge.child not in finished:
                active[edge.child] = len(stack)
                path.append(edge)
                stack.append((edge.child, iter(outgoing[edge.child])))
