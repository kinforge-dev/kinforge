"""Check schema 1.1 static placement across export and inspection."""

import json
import logging
from pathlib import Path

import pytest
from defusedxml.ElementTree import fromstring

from kinforge import api
from kinforge.cli import main
from kinforge.exporters.capabilities import preflight
from kinforge.review.query import inspect_model

ROOT = Path(__file__).resolve().parents[1]
WAREHOUSE = ROOT / "examples" / "warehouse_world_static.json"
STATIC_FLAGS = {
    "floor": True,
    "shelf_a": True,
    "shelf_b": True,
    "cart_1": False,
    "cart_2": False,
}


@pytest.mark.parametrize("name", ["industrial_arm", "warehouse_world"])
def test_schema_1_0_sdf_matches_golden_bytes(name: str) -> None:
    """Keep historical SDF bytes except for the golden file's final newline."""
    model = api.compile(api.load(ROOT / "examples" / f"{name}.json"))
    golden = (ROOT / "tests" / "golden" / f"{name}.sdf").read_bytes()
    assert all(not instance.static for instance in model.instances.values())
    assert api.render(model) + b"\n" == golden


def test_static_world_build(tmp_path: Path) -> None:
    """Build the new example and keep all non-static output identical."""
    model = api.compile(api.load(WAREHOUSE))
    assert model.version == "1.1"
    assert {name: inst.static for name, inst in model.instances.items()} == STATIC_FLAGS
    out = tmp_path / "warehouse.sdf"
    assert main(["build", str(WAREHOUSE), "--out", str(out)]) == 0
    sdf = out.read_bytes()
    assert sdf == api.render(model)
    scene = fromstring(sdf)
    assert {
        node.get("name"): node.findtext("static")
        for node in scene.findall("world/model")
    } == {name: "true" if value else "false" for name, value in STATIC_FLAGS.items()}
    golden = (ROOT / "tests/golden/warehouse_world.sdf").read_bytes()
    assert (
        sdf.replace(b"<static>true</static>", b"<static>false</static>") + b"\n"
        == golden
    )


@pytest.mark.parametrize("static", [False, True])
def test_single_instance_static_flag(tmp_path: Path, static: bool) -> None:
    """Apply explicit true or false to the single-model SDF form."""
    data = json.loads(WAREHOUSE.read_text())
    floor = data["instances"][0]
    floor["static"] = static
    data["instances"] = [floor]
    source = tmp_path / "floor.json"
    source.write_text(json.dumps(data))
    scene = fromstring(api.render(api.compile(api.load(source))))
    assert scene.find("world") is None
    assert scene.findtext("model/static") == ("true" if static else "false")


def test_urdf_preflight_and_selection(caplog: pytest.LogCaptureFixture) -> None:
    """Warn for static instances and log only the selected instance's loss."""
    model = api.compile(api.load(WAREHOUSE))
    findings = [d for d in preflight(model, "urdf") if d.code == "KF413"]
    assert [(d.pointer, d.severity) for d in findings] == [
        (f"/instances/{name}/static", "warning")
        for name in ("floor", "shelf_a", "shelf_b")
    ]
    assert not any(d.code == "KF413" for d in preflight(model, "sdf"))

    with caplog.at_level(logging.WARNING, logger="kinforge.exporters.capabilities"):
        assert (
            fromstring(api.render(model, "urdf", instance="floor")).find("static")
            is None
        )
    assert [r.message for r in caplog.records if "KF413" in r.message] == [
        "warning KF413 /instances/floor/static: URDF drops the instance's static flag: "
        "instance 'floor'. Use SDF output to preserve static behavior."
    ]
    caplog.clear()
    api.render(model, "urdf", instance="cart_1")
    assert "KF413" not in caplog.text


@pytest.mark.parametrize("fmt", ["json", "text"])
def test_inspect_static_instances(fmt: str, capsys: pytest.CaptureFixture[str]) -> None:
    """Expose the flag in the Python report and both CLI output formats."""
    model = api.compile(api.load(WAREHOUSE))
    report = inspect_model(model)
    assert {item.name: item.static for item in report.instances} == STATIC_FLAGS
    assert main(["inspect", str(WAREHOUSE), "--format", fmt]) == 0
    out = capsys.readouterr().out
    if fmt == "json":
        data = json.loads(out)
        assert data["version"] == "1.1"
        assert {
            item["name"]: item["static"] for item in data["instances"]
        } == STATIC_FLAGS
    else:
        assert "Kinforge model version 1.1" in out
        lines = out.splitlines()
        for name, value in STATIC_FLAGS.items():
            (line,) = [line for line in lines if line.startswith(f"  {name}: ")]
            assert f" static={'true' if value else 'false'} " in line
