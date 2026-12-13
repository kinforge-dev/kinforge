# 3D viewer

`kinforge view` draws a compiled model in a browser. It is optional: the
compiler and exporters never import it.

```bash
pip install "kinforge[viewer]"
kinforge view examples/industrial_arm.json            # http://127.0.0.1:8080
kinforge view examples/dual_arm.json --port 9000
kinforge view examples/industrial_arm.json --html arm.html
```

Without the extra, `kinforge view` prints one line
(`pip install "kinforge[viewer]"`) and exits with status 2.

The server listens on 127.0.0.1 only. The page has one slider per revolute or
prismatic joint, grouped by instance and limited to the declared limits, plus
buttons to return to the initial joint positions or to zero every joint.

## What is drawn

Poses come from `forward_kinematics`, so the viewer shows the same placements
and joint states as `kinforge inspect`.

- Each body is one node. Its geometry follows the geometry rule: a cylinder
  starts at the body origin and extends along +Z (its centre is offset by half
  its length), and boxes and spheres are centred on the origin. The scene calls
  `kinforge.model.body.geometry_origin`, the same function both exporters use,
  and a test checks that the scene and the SDF and URDF output place every
  primitive identically.
- Visual geometry is drawn; a body with only collision geometry shows that.
- Each frame is an RGB triad (x red, y green, z blue).
- Each instance has its own colour.
- Meshes are not drawn. They are logged as warnings with the JSON pointer of
  the body.

The scene is built by `kinforge.viewer.scene`, which does not import viser and
is tested without it. `kinforge.viewer.viser_app` sends it to viser. The main
coverage floors omit `viser_app.py`; the advisory `Viewer` CI job installs viser
and measures coverage of `kinforge/viewer` with its own floor (90%).

## The static page

`--html OUT` records the scene with viser's serializer. When the model declares
`initial_joints`, the page plays the joints from zero to their initial
positions and back, with a play bar. The page is about 830 KB because it
carries viser's client, so it is not committed. It opens directly from disk
(tested from `file://` in Chromium; other browsers are untested). Produce it
with `kinforge view FILE --html OUT`, or download the `media` artifact of the
manual Media workflow.

## Regenerating the README media

```bash
pip install -e ".[viewer]" playwright
python -m playwright install chromium
python tools/render_media.py
```

This captures the real viewer in headless Chromium and writes
`docs/assets/industrial_arm.gif`, `industrial_arm.png` and `dual_arm.png`. With
`--html` it also writes `industrial_arm.html`, which is not committed. The output was identical across two runs on one machine.
The script forces Chromium's software renderer (SwiftShader) on every
platform. Byte-identical output across different machines or platforms has not
been verified, so regenerate on one platform.

The manually triggered workflow `.github/workflows/media.yml` runs the same
script with `--html` on a GitHub runner and uploads the files as an artifact. It never
commits or pushes.
