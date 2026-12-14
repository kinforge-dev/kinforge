"""External SDF models placed as ``<include>``, parsed by libsdformat (#56).

Skipped with the rest of the conformance tests when the bindings are missing. The
relative include URIs resolve against the directory the world is loaded from, so the
test builds into the example's own directory layout and loads from there.
"""

import shutil

import pytest
from test_sdformat import ROOT, compile_file, sdformat, to_transform

from kinforge.exporters.sdf import render_sdf  # noqa: E402
from kinforge.model.pose import Pose, Transform  # noqa: E402

EXAMPLE = ROOT / "examples" / "external_models.json"
AUTHORED = {
    "crate_left": ((1.5, -0.6, 0.25), (0.0, 0.0, 0.0)),
    "crate_right": ((1.5, 0.6, 0.25), (0.0, 0.0, 1.5707963267948966)),
    "rack": ((3.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
}


@pytest.fixture
def placed(tmp_path, monkeypatch):
    shutil.copytree(EXAMPLE.parent / "models", tmp_path / "models")
    document = tmp_path / EXAMPLE.name
    shutil.copy(EXAMPLE, document)
    monkeypatch.chdir(tmp_path)
    world_file = tmp_path / "world.sdf"
    world_file.write_bytes(render_sdf(compile_file(document)))
    root = sdformat.Root()
    root.load(str(world_file))  # raises SDFErrorsException on any error
    assert root.world_count() == 1
    return root.world_by_index(0)


def test_libsdformat_resolves_every_include_as_a_named_model(placed):
    names = {placed.model_by_index(i).name() for i in range(placed.model_count())}
    assert names == {"arm1", *AUTHORED}


@pytest.mark.parametrize("name", AUTHORED)
def test_an_included_model_sits_at_the_pose_the_document_gave(placed, name):
    xyz, rpy = AUTHORED[name]
    expected = Transform.from_pose(Pose(xyz, rpy))
    got = to_transform(placed.model_by_name(name).semantic_pose().resolve())
    assert got.translation == pytest.approx(expected.translation, abs=1e-9)
    for g, e in zip(got.rotation, expected.rotation, strict=True):
        assert g == pytest.approx(e, abs=1e-9)


def test_the_declared_anchors_exist_inside_the_included_models(placed):
    assert placed.model_by_name("crate_left").frame_name_exists("top")
    assert placed.model_by_name("crate_right").link_name_exists("box")
    assert placed.model_by_name("rack").link_name_exists("base_link")
