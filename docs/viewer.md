# 3D viewer

`kinforge view` draws a compiled model in a browser. It is optional: the
compiler and exporters never import it.

```bash
pip install "kinforge[viewer]"
kinforge view examples/industrial_arm.json            # http://127.0.0.1:8080
kinforge view examples/dual_arm.json --port 9000
kinforge view examples/industrial_arm.json --html arm.html
kinforge view robot.urdf --package my_description=path/to/my_description
```

Without the extra, `kinforge view` prints one line
(`pip install "kinforge[viewer]"`) and exits with status 2.

The server listens on 127.0.0.1 only. The page has one slider per revolute or
prismatic joint, grouped by instance and limited to the declared limits, plus
buttons to return to the initial joint positions or to zero every joint.

## URDF files

`kinforge view FILE.urdf` reads a pre-expanded URDF (no xacro) with
`kinforge.importers.urdf.read_urdf`, so the poses come from Kinforge's forward
kinematics. Pass `--package NAME=DIR` once per ROS package to resolve
`package://NAME/...` mesh URIs.

- Meshes (STL, OBJ, DAE) are loaded with trimesh, scaled by the URDF `scale`
  and placed by the geometry's own `<origin>`. Collada (`.dae`) files need
  `pycollada`, which the `viewer` extra installs.
- A relative or `file:` mesh URI resolves under the URDF's directory and
  `package://NAME/` under the directory given for NAME. A path that leaves its
  directory (by `..` or a symbolic link), an absolute path elsewhere or a
  network URI is refused.
- A visual mesh that cannot be loaded falls back to the link's collision
  geometry, and then to a small marker. Each fallback is logged.
- URDF content outside Kinforge's analysis subset (for example `<dynamics>`)
  is not drawn; the command reports how many items were skipped.

### Untrusted URDF files

Viewing a URDF loads every mesh it names. Meshes are parsed by trimesh, and
Collada files by pycollada, with no size limit, so a hostile file can use a lot
of memory or time. The viewer only opens files under the model directory and the
`--package` directories (see above), but view URDFs and meshes you do not trust
only in a disposable environment.

The [notebooks](../notebooks/README.md) show the viewer inside Jupyter
(`notebooks/02_urdf_roundtrip.ipynb` embeds the page that `--html` writes).

## What is drawn

Poses come from `forward_kinematics`, so the viewer shows the same placements
and joint states as `kinforge inspect`.

- Each body is one node. Its geometry follows the geometry rule: a cylinder
  starts at the body origin and extends along +Z (its centre is offset by half
  its length), and boxes and spheres are centred on the origin. The scene calls
  `kinforge.model.body.geometry_placement`: the geometry's own `origin` when it
  has one (read from a URDF, or schema 1.1), otherwise the rule, which both
  exporters share. A test checks that the scene and the SDF and URDF output
  place every primitive identically.
- Visual geometry is drawn; a body with only collision geometry shows that.
- Each frame is an RGB triad (x red, y green, z blue).
- Each instance has its own colour.
- Meshes are drawn when they can be found (see URDF files above). A Kinforge
  JSON model resolves them relative to the JSON file.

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
`docs/assets/industrial_arm.gif` and `industrial_arm.png`. Every
image is 800 by 500 pixels with the same camera angle, lighting and background;
the camera frames the whole animation (a first pass without the floor grid finds
everything that is drawn in any pose, and the union plus a margin is cropped to
the canvas), so nothing is clipped. With
`--html` it also writes `industrial_arm.html`, which is not committed. The output was identical across two runs on one machine.
The script forces Chromium's software renderer (SwiftShader) on every
platform. Byte-identical output across different machines or platforms has not
been verified, so regenerate on one platform.

The manually triggered workflow `.github/workflows/media.yml` runs the same
script with `--html` on a GitHub runner and uploads the files as an artifact. It never
commits or pushes.

## The UR5e demo

The README hero is the Universal Robots UR5e, moving through its joint range
under Kinforge's forward kinematics. Nothing from the robot's description is
committed: `tools/ur5e.py` downloads the official ROS 2 description from
`UniversalRobots/Universal_Robots_ROS2_Description` at commit
`0eb1a861f7772fceb38510d90fa2f98ec668070c` (tag 4.4.1), checks the archive
against a recorded SHA-256, unpacks it into a cache directory and expands the
xacro with the `xacro` package (`pip install xacro`; no ROS install is needed).

```bash
pip install -e ".[viewer]" playwright xacro
python -m playwright install chromium
python tools/render_media.py --only ur5e        # docs/assets/ur5e.gif and ur5e.png
```

`fetch` reuses a cache directory that already holds the unpacked description
without hashing it again, so point `--cache` at a directory you trust. GitHub
does not promise byte-stable archives. If the recorded checksum stops
matching, the tool refuses the download; check the new archive before updating
the constant.

The UR5e description is the `ur_description` package of the Universal Robots
ROS 2 description repository, released under the BSD 3-Clause licence. The
copyright holders and the full licence text are in
[third-party-notices.md](third-party-notices.md), as the licence requires for
the rendered images. This project is not endorsed by Universal Robots.

### Round trip

`tests/test_viewer_roundtrip.py` reads the UR5e URDF, exports it again with
`kinforge.exporters.urdf.render_urdf`, and loads both files with yourdfpy, the
URDF library behind viser's own `ViserUrdf`. It asserts that every link has the
same pose in the original, in the re-export and in Kinforge's
`forward_kinematics`, at three joint configurations. It skips without network,
viser, yourdfpy or xacro.

The picture below is the same robot at one joint configuration, as read (left)
and as Kinforge exports it (right), both drawn by viser's own `ViserUrdf` rather
than by Kinforge's scene:

![The UR5e from its original URDF and from Kinforge's re-export, drawn identically](assets/ur5e_roundtrip.png)

`test_every_visual_mesh_keeps_its_pose_and_file` goes further than link poses:
it compares the world pose, mesh file and scale of each of the seven visual
meshes in the original, the re-export and Kinforge's own scene, at the same three
configurations. This works because the model keeps each geometry's `origin` (schema
1.1, [geometry origin](schema.md#geometry-origin)), the importer reads it and the
URDF exporter writes it back. Kinforge exports joints sorted by name, so set
joint values by name, not by position, when comparing two robots.
