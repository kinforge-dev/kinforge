"""Names the exporters generate must never repeat a name the user declared."""

from collections.abc import Iterable

from kinforge.errors import Diagnostic, ExportError, pointer
from kinforge.utils.names import FRAME_JOINT_SUFFIX, frame_joint_name


def check_frame_joint_names(frames: Iterable[str], taken: Iterable[str]) -> None:
    """Fail when a generated ``<frame>__fixed`` joint repeats an existing name.

    ``taken`` holds every link, frame and joint name in the same scope. The
    parser already reserves the suffix, so this guards hand-built models.
    """
    used = set(taken)
    for frame in sorted(frames):
        generated = frame_joint_name(frame)
        if generated in used:
            raise ExportError(
                diagnostics=(
                    Diagnostic(
                        pointer("frames", frame),
                        "KF204",
                        f"Name {generated!r} is reserved for the fixed joint "
                        f"generated for frame {frame!r}",
                        remedy=f"Rename the element ending in {FRAME_JOINT_SUFFIX!r}.",
                    ),
                )
            )
