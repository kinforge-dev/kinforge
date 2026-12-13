"""The packaged demo models and ``kinforge init``."""

import json
import os
import subprocess  # nosec B404
import sys
from importlib import resources
from pathlib import Path

import pytest

from kinforge.cli import main
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.demo import FILES
from kinforge.errors import KinforgeError
from kinforge.parser.loader import load_document

ROOT = Path(__file__).resolve().parent.parent
ORIGINALS = {
    "dual_arm.json": ROOT / "examples/dual_arm.json",
    "dual_arm_moved.json": ROOT / "tests/fixtures/dual_arm_moved.json",
    "dual_arm_broken.json": ROOT / "tests/fixtures/dual_arm_broken.json",
}


def packaged(name):
    return resources.files("kinforge.demo").joinpath(name).read_bytes()


@pytest.mark.parametrize("name", sorted(ORIGINALS))
def test_packaged_copies_match_the_repository_files_byte_for_byte(name):
    if not ORIGINALS[name].exists():
        pytest.skip("examples and fixtures are not in this distribution")
    assert packaged(name) == ORIGINALS[name].read_bytes()


def test_shoulder_variant_differs_from_baseline_only_in_the_joint_parent():
    base = json.loads(packaged("dual_arm.json"))
    broken = json.loads(packaged("dual_arm_broken_shoulder.json"))
    assert broken["model"]["joints"][0]["parent"] == "missing_base"
    broken["model"]["joints"][0]["parent"] = base["model"]["joints"][0]["parent"]
    assert broken == base


@pytest.mark.parametrize(
    "name, pointer",
    [
        ("dual_arm_broken.json", "/model/frames/1/attached_to"),
        ("dual_arm_broken_shoulder.json", "/model/joints/0/parent"),
    ],
)
def test_broken_variants_report_kf201_at_the_broken_reference(name, pointer, tmp_path):
    path = tmp_path / name
    path.write_bytes(packaged(name))
    with pytest.raises(KinforgeError) as caught:
        compile_v1(load_document(path))
    assert [(d.code, d.pointer) for d in caught.value.diagnostics] == [
        ("KF201", pointer)
    ]


def test_demo_lists_every_packaged_file():
    listed = {p.name for p in resources.files("kinforge.demo").iterdir()}
    assert set(FILES) <= listed
    assert {n for n in listed if n.endswith(".json")} == set(FILES)


# --- init -----------------------------------------------------------------------


def test_init_copies_every_file_into_a_new_nested_directory_with_spaces(
    tmp_path, capsys
):
    target = tmp_path / "my demo" / "kinforge work"
    assert main(["init", str(target)]) == 0
    assert "Wrote 4 demo files" in capsys.readouterr().out
    assert sorted(p.name for p in target.iterdir()) == sorted(FILES)
    for name in FILES:
        assert (target / name).read_bytes() == packaged(name)


def test_init_refuses_to_overwrite_and_writes_nothing(tmp_path, capsys, caplog):
    (tmp_path / "dual_arm_moved.json").write_text("mine")
    assert main(["init", str(tmp_path)]) == 1
    assert (
        "Refusing to overwrite dual_arm_moved.json"
        in caplog.text + capsys.readouterr().err
    )
    assert sorted(p.name for p in tmp_path.iterdir()) == ["dual_arm_moved.json"]
    assert (tmp_path / "dual_arm_moved.json").read_text() == "mine"


def test_init_force_replaces_existing_files(tmp_path):
    (tmp_path / "dual_arm.json").write_text("mine")
    assert main(["init", str(tmp_path), "--force"]) == 0
    assert (tmp_path / "dual_arm.json").read_bytes() == packaged("dual_arm.json")


def test_init_into_an_existing_empty_directory(tmp_path):
    assert main(["init", str(tmp_path)]) == 0
    assert len(list(tmp_path.iterdir())) == len(FILES)


def test_init_rejects_a_file_as_target(tmp_path, caplog, capsys):
    target = tmp_path / "file"
    target.write_text("x")
    assert main(["init", str(target)]) == 1
    assert "not a directory" in caplog.text + capsys.readouterr().err
    assert target.read_text() == "x"


def test_init_usage_error_without_directory():
    assert (
        subprocess.run(  # nosec B603
            [sys.executable, "-m", "kinforge.cli", "init"],
            capture_output=True,
            env={k: v for k, v in os.environ.items() if k != "KINFORGE_DEBUG"},
        ).returncode
        == 2
    )


def test_initialised_models_validate_and_build(tmp_path):
    target = tmp_path / "a b"
    assert main(["init", str(target)]) == 0
    assert main(["validate", str(target / "dual_arm.json")]) == 0
    assert main(["validate", str(target / "dual_arm_broken_shoulder.json")]) == 1
    out = target / "cell.sdf"
    assert main(["build", str(target / "dual_arm.json"), "--out", str(out)]) == 0
    assert out.exists()
