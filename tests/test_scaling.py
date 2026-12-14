"""Scaling and linear-membership regression tests."""

from __future__ import annotations

import importlib.util
import json
import sys
from dataclasses import replace
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from defusedxml.ElementTree import fromstring

from kinforge.compiler.compiled import InstanceMembers
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.exporters.sdf import render_sdf
from kinforge.exporters.urdf import render_urdf
from kinforge.parser.models_v0 import DocumentV0

ROOT = Path(__file__).resolve().parents[1]
SIMPLE_ARM = ROOT / "examples" / "simple_arm.json"


def _simple_arm_document(
    placements: int, template: dict[str, Any] | None = None
) -> DocumentV0:
    base = (
        json.loads(SIMPLE_ARM.read_text(encoding="utf-8"))
        if template is None
        else template
    )
    assembly_name = base["assemblies"][0]["name"]
    return DocumentV0.model_validate(
        {
            "version": base["version"],
            "model": base["model"],
            "assemblies": base["assemblies"],
            "instances": [
                {
                    "name": f"arm_{i}",
                    "assembly": assembly_name,
                    "namespace": f"arm_{i}",
                    "pose": {"xyz": [float(i), 0.0, 0.0], "rpy": [0.0, 0.0, 0.0]},
                }
                for i in range(placements)
            ],
        }
    )


def test_validate_checks_body_membership_without_rescanning_bodies() -> None:
    """CompiledModel.validate() does not iterate over all bodies per instance."""

    class CountingBodies(dict):  # type: ignore[type-arg]
        scanned = 0

        def __iter__(self):
            for key in super().__iter__():
                self.scanned += 1
                yield key

    model = compile_v0(_simple_arm_document(200))
    counted = CountingBodies(model.bodies)
    model.bodies = counted
    model.validate()
    # KinematicGraph.validate() scans bodies twice; _check_members performs O(1) key lookups.
    assert counted.scanned == 2 * len(model.bodies)


def test_invalid_body_membership_rejected() -> None:
    """_check_members still rejects body references missing from model.bodies."""
    model = compile_v0(_simple_arm_document(2))
    inst = model.instances["arm_0"]
    assert inst.members is not None
    bad_members = InstanceMembers(
        bodies={"arm_base": "arm_0/arm_base", "arm_link": "missing/body"},
        joints=dict(inst.members.joints),
        frames=dict(inst.members.frames),
    )
    model.instances["arm_0"] = replace(inst, members=bad_members)
    with pytest.raises(ValueError, match="Invalid body membership"):
        model.validate()


@pytest.mark.parametrize("placements", [1, 2, 4])
def test_emitted_links_scale_with_placements(placements: int) -> None:
    """Emitted SDF and URDF links equal placements * (2 bodies + 1 frame)."""
    model = compile_v0(_simple_arm_document(placements))
    sdf_root = fromstring(render_sdf(model))
    assert len(sdf_root.findall(".//link")) == 3 * placements
    # URDF is one robot per placement.
    for name in model.instances:
        urdf_root = fromstring(render_urdf(model, instance=name))
        assert len(urdf_root.findall("link")) == 3


def _load_scaling_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "benchmarks_scaling", ROOT / "benchmarks" / "scaling.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_scaling_benchmark_cli(capsys: pytest.CaptureFixture[str]) -> None:
    """benchmarks/scaling.py runs and prints growth factors per doubling."""
    scaling = _load_scaling_module()
    assert scaling.main(["--sizes", "4,8", "--repeat", "1"]) == 0
    out = capsys.readouterr().out
    assert "compile (ms)" in out
    assert "render_sdf (ms)" in out
    assert "render_urdf (ms)" in out
    assert "x" in out


def _families() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "benchmarks_families", ROOT / "benchmarks" / "families.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("carts", [1, 2, 4])
def test_warehouse_links_are_the_fixed_part_plus_the_carts(carts: int) -> None:
    """Emitted links = the floor and shelves + carts * (2 bodies + 1 frame)."""
    from kinforge.compiler.compiler_v1 import compile_v1
    from kinforge.parser.loader import parse_object

    families = _families()
    model = compile_v1(parse_object(families.repeated_cells(carts)))
    fixed = len(model.bodies) - 2 * carts  # the floor and the shelves
    assert fixed == len(families.repeated_cells(0)["instances"])
    links = len(fromstring(render_sdf(model)).findall(".//link"))
    assert links == fixed + 3 * carts
    for name in model.instances:
        if name.startswith("cart_"):
            assert (
                len(fromstring(render_urdf(model, instance=name)).findall("link")) == 3
            )
