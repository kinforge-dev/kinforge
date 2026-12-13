"""Resolve every declared assembly before expanding any placements."""

from kinforge.errors import CompileError, Diagnostic, pointer
from kinforge.model.assembly import Assembly
from kinforge.parser.models_v0 import DocumentV0, Joint


def _validate_tree(
    assembly: Assembly,
    index: int,
    joints: dict[str, tuple[int, Joint]],
) -> None:
    children: dict[str, list[str]] = {name: [] for name in assembly.bodies}
    incoming: dict[str, str] = {}
    for position, name in enumerate(assembly.joints):
        joint_index, joint = joints[name]
        for field, endpoint in (("parent", joint.parent), ("child", joint.child)):
            if endpoint not in children:
                issue = Diagnostic(
                    pointer("model", "joints", joint_index, field),
                    "KF304",
                    f"Assembly {assembly.name!r} lacks {field} {endpoint!r} of joint {name!r}",
                    related=(pointer("assemblies", index, "joints", position),),
                )
                raise CompileError(diagnostics=(issue,))
        children[joint.parent].append(joint.child)
        incoming[joint.child] = name

    root = assembly.root
    root_path = pointer("assemblies", index, "root")
    if root in incoming:
        edge = incoming[root]
        candidates = [body for body in children if body not in incoming]
        issue = Diagnostic(
            root_path,
            "KF305",
            f"Assembly {assembly.name!r} declares root {root!r} with incoming joint "
            f"{edge!r}. Bodies without incoming joints: {candidates}",
            related=(pointer("model", "joints", joints[edge][0], "child"),),
        )
        raise CompileError(diagnostics=(issue,))

    seen = {root}
    pending = [root]
    while pending:
        for child in children[pending.pop()]:
            if child not in seen:
                seen.add(child)
                pending.append(child)

    if len(seen) != len(children):
        missing = [body for body in children if body not in seen]
        issue = Diagnostic(
            root_path,
            "KF306",
            f"Assembly {assembly.name!r} cannot reach {missing} from declared root {root!r}",
            related=(pointer("assemblies", index, "bodies"),),
        )
        raise CompileError(diagnostics=(issue,))


def resolve_assemblies(doc: DocumentV0) -> dict[str, Assembly]:
    bodies = {body.name for body in doc.model.bodies}
    joints = {joint.name: (i, joint) for i, joint in enumerate(doc.model.joints)}
    resolved = {}
    for index, source in enumerate(doc.assemblies):
        assembly = Assembly(
            source.name, source.root, list(source.bodies), list(source.joints)
        )
        try:
            assembly.validate()
        except ValueError as exc:
            issue = Diagnostic(pointer("assemblies", index, "root"), "KF305", str(exc))
            raise CompileError(diagnostics=(issue,)) from exc
        for field, members, known in (
            ("bodies", assembly.bodies, bodies),
            ("joints", assembly.joints, joints),
        ):
            for position, member in enumerate(members):
                if member not in known:
                    issue = Diagnostic(
                        pointer("assemblies", index, field, position),
                        "KF304",
                        f"Assembly {assembly.name!r} references unknown {field} member {member!r}",
                    )
                    raise CompileError(diagnostics=(issue,))
        _validate_tree(assembly, index, joints)
        resolved[assembly.name] = assembly
    return resolved
