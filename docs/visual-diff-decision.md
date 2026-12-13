# KF-063 offline visual diff decision

> **Update: the "defer a maintained viewer" conclusion below is superseded.**
> Kinforge now ships a maintained 3D viewer, `kinforge view` (#139; see
> [the viewer guide](viewer.md)), which draws a model or a URDF robot with a
> slider per joint and can write a self-contained page. What this decision still
> says is limited to the *comparison of two revisions*: `kinforge view` shows one
> model, not a before and after, so the SVG prototype, its limits and the pending
> paired reviewer trial below are unchanged, and a maintained two-revision visual
> diff remains deferred until reviewer demand is shown.

**Defer a maintained viewer.** The prototype shows that an offline SVG can
locate a known placement change. The #66 assessment issue records reviewer
demand as unassessed. This branch has no reviewer timing data or clearance
regression fixture. The semantic diff already identifies the authored placement
edit for the dual-arm pair.

## Reproduce the comparison

Run this from the repository root with Kinforge's Python environment.
Open the resulting SVG in a local image viewer or browser.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from kinforge.review.diff import compare
from kinforge.review.visual import render_svg

result = compare("examples/dual_arm.json", "tests/fixtures/dual_arm_moved.json")
assert result.base is not None and result.head is not None
print(result.to_json())
with TemporaryDirectory() as directory:
    folder = Path(directory)
    for view in ("top", "front", "side"):
        path = folder / f"{view}.svg"
        path.write_text(render_svg(result.base, result.head, view=view), encoding="utf-8")
        print(path)
    input("Press Enter when done reviewing the SVGs. ")
```

| Evidence | Dual-arm result |
| --- | --- |
| Semantic diff JSON | One authored edit, `right` placement world X from 2.0 to 2.25 m |
| SVG, top and front | The four `right/*` body and frame origins move +250 mm in world X. No `left/*` origin is listed as moved. |
| SVG, side | The world X shift projects to zero. The movement labels still report +250 mm along X. |
| Text-only check | The SVG description and the visible movement list both identify `right/tool0` and its signed delta. Different marker sizes and dashed and solid joints distinguish the revisions without reliance on color. |
| Repeatability | Tests parse the SVG with defusedxml, compare repeat renders byte for byte, and check an unchanged pair. The only URL literal is the SVG namespace identifier. |

The renderer takes the compiled pair returned by `compare` and uses forward
kinematics for world origins. Base and head share one scale within each view.
Circles indicate bodies and diamonds indicate frames. The two revisions use
the same fixed-size canvas, labeled world directions and a scale bar.

## Limits and next evidence

The drawing shows origins and parent-child joint lines. Geometry is unavailable
in the prototype, including meshes, collision shapes and clearance volumes.
Views are limited to orthographic top, front and side. Rotation-only changes can
leave origins unchanged, and projected markers or labels can crowd together in
dense workcells. The full semantic diff remains available for authored changes
such as a different joint limit or a replaced mesh.

For a paired review, give reviewers the semantic report and SVG in alternating
order. For the dual-arm pair, ask which placement moved, along which world axis,
and by how much. Use the clearance regression as a second task when its fixture
is available. Record time to the first correct answer and wrong or incomplete
answers for each format. This run establishes the known answer from automated
checks. The Markdown report comparison, timing study and clearance task remain
pending. Revisit the decision when repeat reviewer use and a paired trial show
an accuracy or time advantage over the text report.
