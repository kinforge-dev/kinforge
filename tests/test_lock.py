"""Lock file: component and mesh digests, --frozen builds (#51)."""

import json
import os
import shutil
import subprocess  # nosec B404
import sys
from pathlib import Path

import pytest

from kinforge.cli import main
from kinforge.errors import KinforgeError
from kinforge.lock import (
    canonical_sha256,
    compute_lock,
    default_lock_path,
    read_lock,
    render_lock,
    verify_lock,
)

ROOT = Path(__file__).resolve().parents[1]

COMPONENT = {
    "format": "kinforge.component/1",
    "name": "roller",
    "version": "1",
    "parameters": {},
    "model": {
        "bodies": [
            {
                "name": "frame",
                "mass": 2.0,
                "visual": {"type": "mesh", "uri": "meshes/roller.stl"},
            }
        ],
        "joints": [],
        "frames": [],
    },
    "assembly": {"root": "frame"},
}


def project(tmp_path: Path, name: str = "cell") -> Path:
    (tmp_path / "parts").mkdir(parents=True, exist_ok=True)
    (tmp_path / "meshes").mkdir(exist_ok=True)
    (tmp_path / "parts/roller.component.json").write_text(json.dumps(COMPONENT))
    (tmp_path / "meshes/roller.stl").write_bytes(b"solid roller\n" * 40)
    (tmp_path / "meshes/plate.stl").write_bytes(b"solid plate\n")
    document = tmp_path / f"{name}.json"
    document.write_text(
        json.dumps(
            {
                "version": "1.1",
                "components": [
                    {
                        "name": "roller",
                        "version": "1",
                        "path": "parts/roller.component.json",
                    }
                ],
                "model": {
                    "bodies": [
                        {
                            "name": "plate",
                            "mass": 1.0,
                            "visual": {"type": "mesh", "uri": "meshes/plate.stl"},
                        },
                        {
                            "name": "far",
                            "mass": 1.0,
                            "visual": {
                                "type": "mesh",
                                "uri": "package://robot/far.dae",
                            },
                        },
                    ],
                    "joints": [
                        {
                            "name": "j",
                            "type": "fixed",
                            "parent": "plate",
                            "child": "far",
                        }
                    ],
                },
                "assemblies": [
                    {
                        "name": "p",
                        "root": "plate",
                        "bodies": ["plate", "far"],
                        "joints": ["j"],
                    }
                ],
                "instances": [
                    {"name": "r", "component": "roller@1"},
                    {"name": "base", "assembly": "p", "pose": {"xyz": [1, 0, 0]}},
                ],
            }
        )
    )
    return document


def lock(document: Path) -> Path:
    path = default_lock_path(document)
    path.write_bytes(render_lock(compute_lock(document, path)))
    return path


def problems(document: Path) -> list[str]:
    path = default_lock_path(document)
    return [d.message for d in verify_lock(document, read_lock(path), path)]


# --- content ---------------------------------------------------------------------


def test_the_lock_records_document_components_assets_and_what_it_cannot_hash(tmp_path):
    document = project(tmp_path)
    data = json.loads(lock(document).read_text())
    assert data["format"] == "kinforge.lock/1"
    assert data["kinforge_interpretation"] == {
        "document_version": "1.1",
        "profile": "components/1",
    }
    assert data["document"]["path"] == "cell.json"
    (component,) = data["components"]
    assert component["id"] == "roller@1" and component["depends_on"] == []
    assert component["path"] == "parts/roller.component.json"
    assert component["sha256"] == canonical_sha256(COMPONENT)
    assets = {a["uri"]: a for a in data["assets"]}
    assert set(assets) == {"meshes/plate.stl", "meshes/roller.stl"}
    assert assets["meshes/roller.stl"]["used_by"] == ["roller@1"]
    assert assets["meshes/plate.stl"]["used_by"] == ["document"]
    assert data["unlocked"] == ["package://robot/far.dae"]
    assert not any(os.path.isabs(a["path"]) for a in data["assets"])


def test_a_second_compute_gives_identical_bytes(tmp_path):
    document = project(tmp_path)
    path = default_lock_path(document)
    first = render_lock(compute_lock(document, path))
    assert first == render_lock(compute_lock(document, path)) and first.endswith(b"\n")


def test_bytes_do_not_depend_on_the_hash_seed(tmp_path):
    document = project(tmp_path)
    outputs = []
    for seed in ("1", "2"):
        env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": str(ROOT)}
        subprocess.run(  # nosec B603
            [sys.executable, "-m", "kinforge.cli", "lock", str(document)],
            check=True,
            env=env,
            capture_output=True,
        )
        outputs.append(default_lock_path(document).read_bytes())
    assert outputs[0] == outputs[1]


def test_a_document_with_nothing_else_locks_itself_alone(tmp_path):
    path = tmp_path / "simple_arm.json"
    shutil.copy(ROOT / "examples/simple_arm.json", path)
    data = json.loads(lock(path).read_text())
    assert data["components"] == [] and data["assets"] == [] and data["unlocked"] == []
    assert problems(path) == []


# --- verification ----------------------------------------------------------------


def test_a_copied_project_still_verifies(tmp_path):
    source = tmp_path / "one"
    source.mkdir()
    lock(project(source))
    copy = tmp_path / "two with space"
    shutil.copytree(source, copy)
    assert problems(copy / "cell.json") == []


def test_a_changed_mesh_names_the_chain_and_both_digests(tmp_path):
    document = project(tmp_path)
    lock(document)
    (tmp_path / "meshes/roller.stl").write_bytes(b"changed")
    (found,) = problems(document)
    assert found.startswith("cell.json -> roller@1 -> meshes/roller.stl: locked ")
    assert "now" in found and "absent" not in found


def test_a_changed_component_value_fails_but_reformatting_does_not(tmp_path):
    document = project(tmp_path)
    lock(document)
    file = tmp_path / "parts/roller.component.json"
    file.write_text(json.dumps(COMPONENT, indent=4, sort_keys=True))
    assert problems(document) == []
    edited = json.loads(file.read_text())
    edited["model"]["bodies"][0]["mass"] = 3.0
    file.write_text(json.dumps(edited))
    (found,) = problems(document)
    assert found.startswith("cell.json -> roller@1: locked ")


def test_a_changed_document_and_a_changed_external_list_are_reported(tmp_path):
    document = project(tmp_path)
    lock(document)
    data = json.loads(document.read_text())
    data["model"]["bodies"][1]["visual"]["uri"] = "package://robot/other.dae"
    document.write_text(json.dumps(data))
    found = problems(document)
    assert any(m.startswith("cell.json: locked") for m in found)
    assert any("external mesh URIs changed" in m for m in found)


def test_a_removed_mesh_is_reported_as_not_recomputable(tmp_path):
    document = project(tmp_path)
    lock(document)
    (tmp_path / "meshes/plate.stl").unlink()
    (found,) = problems(document)
    assert "Cannot recompute the lock" in found


@pytest.mark.parametrize(
    "content",
    [b"", b"not json", b"[]", b'{"format": "kinforge.lock/1"}'],
)
def test_a_missing_or_malformed_lock_is_kf111(tmp_path, content):
    document = project(tmp_path)
    path = default_lock_path(document)
    if content:
        path.write_bytes(content)
    with pytest.raises(KinforgeError) as caught:
        read_lock(path)
    assert [d.code for d in caught.value.diagnostics] == ["KF111"]


def test_unknown_keys_and_wrong_formats_are_rejected(tmp_path):
    document = project(tmp_path)
    path = lock(document)
    data = json.loads(path.read_text())
    for edit in (
        lambda d: d.update(extra=1),
        lambda d: d.update(format="kinforge.lock/2"),
        lambda d: d["components"][0].update(extra=1),
        lambda d: d["unlocked"].append(3),
    ):
        broken = json.loads(json.dumps(data))
        edit(broken)
        path.write_text(json.dumps(broken))
        with pytest.raises(KinforgeError):
            read_lock(path)


# --- command line ----------------------------------------------------------------


def test_lock_command_is_idempotent_and_frozen_build_succeeds(tmp_path, capsys):
    document = project(tmp_path)
    assert main(["lock", str(document)]) == 0
    first = default_lock_path(document).read_bytes()
    assert main(["lock", str(document)]) == 0
    assert default_lock_path(document).read_bytes() == first
    out = tmp_path / "out" / "cell.sdf"
    assert main(["build", str(document), "--out", str(out), "--frozen"]) == 0
    assert out.exists() and default_lock_path(document).read_bytes() == first


def test_frozen_failure_writes_nothing_and_leaves_the_lock(tmp_path, capsys):
    document = project(tmp_path)
    main(["lock", str(document)])
    before = default_lock_path(document).read_bytes()
    (tmp_path / "meshes/roller.stl").write_bytes(b"other")
    out = tmp_path / "out" / "cell.sdf"
    code = main(["build", str(document), "--out", str(out), "--frozen"])
    assert code == 1
    assert not out.exists() and not out.parent.exists()
    assert default_lock_path(document).read_bytes() == before
    assert "cell.json -> roller@1 -> meshes/roller.stl" in capsys.readouterr().err


def test_frozen_without_a_lock_is_kf111_and_lock_needs_frozen(tmp_path, capsys):
    document = project(tmp_path)
    out = tmp_path / "cell.sdf"
    assert main(["build", str(document), "--out", str(out), "--frozen"]) == 1
    assert "KF111" in capsys.readouterr().err and not out.exists()
    assert main(["build", str(document), "--out", str(out), "--lock", "x"]) == 2


def test_a_lock_in_another_place_is_honoured(tmp_path):
    document = project(tmp_path)
    where = tmp_path / "locks" / "my.lock.json"
    assert main(["lock", str(document), "--lock", str(where)]) == 0
    assert read_lock(where).document_path == "../cell.json"
    out = tmp_path / "o.sdf"
    code = main(
        ["build", str(document), "--out", str(out), "--frozen", "--lock", str(where)]
    )
    assert code == 0
