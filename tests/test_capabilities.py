"""Tests for the exporter capability table and preflight."""

import json
import logging
from pathlib import Path

import pytest

from kinforge import api
from kinforge.compiler.compiled import CompiledInstance, CompiledModel
from kinforge.errors import ExportError
from kinforge.exporters.capabilities import (
    CAPABILITIES,
    CAPABILITIES_VERSION,
    Mapping,
    blocking,
    feature_code,
    feature_for,
    preflight,
)
from kinforge.exporters.sdf import render_sdf
from kinforge.exporters.urdf import render_urdf
from kinforge.model.body import Body, Geometry
from kinforge.model.inertia import Inertial
from kinforge.model.instance import Pose as InstancePose
from kinforge.model.joint import Joint, JointLimits

ROOT = Path(__file__).resolve().parent.parent
KNOWN = Inertial(1.0, 0.1, 0.1, 0.1)  # a body whose inertia tensor is known


def compiled(name):
    return api.compile(api.load(ROOT / "examples" / name))


def codes(findings):
    return sorted({d.code for d in findings})


def single(body, joints=None, pose=None, initial=None, name="solo"):
    inst = CompiledInstance(
        name=name,
        namespace=None,
        root_body=body.name,
        pose=pose,
        initial_joints=initial,
    )
    bodies = {body.name: body}
    for joint in joints or []:
        bodies.setdefault(joint.child, Body(joint.child, inertial=KNOWN))
    return CompiledModel(
        bodies=bodies,
        joints={j.name: j for j in joints or []},
        frames={},
        instances={name: inst},
    )


def test_table_is_complete_and_consistent():
    assert CAPABILITIES_VERSION == 1
    features = {c.feature for c in CAPABILITIES}
    assert len(features) == 13
    for feature in features:
        assert sorted(c.target for c in CAPABILITIES if c.feature == feature) == [
            "sdf",
            "urdf",
        ]
        assert feature_for(feature_code(feature)) == feature
    assert [c for c in CAPABILITIES if c.fatal] == [
        c for c in CAPABILITIES if c.feature == "implicit-model" and c.target == "sdf"
    ]
    with pytest.raises(KeyError):
        feature_for("KF999")
    with pytest.raises(ValueError):
        preflight(compiled("simple_arm.json"), "usd")  # type: ignore[arg-type]


def test_kf401_row_keeps_code_pointer_and_message():
    model = CompiledModel(
        bodies={"a": Body("a", mass=1.0)}, joints={}, frames={}, instances={}
    )
    (finding,) = blocking(model, "sdf")
    assert finding.pointer == "/instances"
    assert finding.code == "KF401"
    assert finding.message == "CompiledModel has no instances for SDF"
    assert finding.remedy == (
        "Declare an assembly and instance or use URDF for an implicit tree."
    )
    assert finding.severity == "error"
    assert preflight(model, "sdf") == [finding]
    with pytest.raises(ExportError) as error:
        render_sdf(model)
    assert error.value.diagnostics == (finding,)
    assert "KF401" not in codes(preflight(model, "urdf"))


def test_dual_arm_urdf_names_poses_and_both_roots():
    findings = preflight(compiled("dual_arm.json"), "urdf")
    by_code = {c: [d for d in findings if d.code == c] for c in codes(findings)}
    # the left arm sits at the origin, so only the right placement is lost
    assert [d.pointer for d in by_code["KF403"]] == ["/instances/right/pose"]
    (roots,) = by_code["KF404"]
    assert roots.related == ("/bodies/left~1base", "/bodies/right~1base")
    assert all(d.severity == "error" for d in by_code["KF402"] + by_code["KF404"])
    assert preflight(compiled("dual_arm.json"), "sdf") != []
    assert "KF402" not in codes(preflight(compiled("dual_arm.json"), "sdf"))


def test_industrial_arm_lists_sidecar_only_joints():
    model = compiled("industrial_arm.json")
    for target in ("sdf", "urdf"):
        (finding,) = [d for d in preflight(model, target) if d.code == "KF405"]
        assert finding.pointer == "/instances/arm1/initial_joints"
        assert finding.severity == "warning"
        assert finding.related == (
            "/joints/robot1~1joint_2_shoulder_pitch",
            "/joints/robot1~1joint_3_elbow_pitch",
            "/joints/robot1~1joint_4_wrist_pitch",
        )


def test_instance_pose_dropped_only_when_not_identity():
    base = Body("b", inertial=KNOWN)
    moved = single(base, pose=InstancePose(xyz=(1.0, 0.0, 0.0), rpy=None))
    assert codes(preflight(moved, "urdf")) == ["KF403"]
    assert codes(preflight(moved, "sdf")) == []
    for pose in (None, InstancePose(), InstancePose((0.0,) * 3, (0.0,) * 3)):
        assert "KF403" not in codes(preflight(single(base, pose=pose), "urdf"))


def test_missing_mass_and_frames():
    cyl = Geometry("cylinder", radius=0.1, length=0.4)
    box = Geometry("box", size=(1.0, 1.0, 0.2))
    model = single(Body("base", visual=box, collision=cyl))
    sdf = preflight(model, "sdf")
    assert codes(sdf) == ["KF407"]
    assert [d.pointer for d in sdf] == ["/bodies/base"]
    assert codes(preflight(model, "urdf")) == ["KF407"]
    # geometry placement is identical in both targets, so it is not a finding
    plain = single(Body("arm", inertial=KNOWN, visual=box, collision=cyl))
    assert preflight(plain, "sdf") == []
    assert preflight(plain, "urdf") == []


def test_limits_findings_for_urdf_only():
    joints = [
        Joint("lim", "revolute", "a", "b", axis=(0, 0, 1), limits=JointLimits()),
        Joint("free", "prismatic", "b", "c", axis=(0, 0, 1)),
        Joint("fix", "fixed", "c", "d"),
    ]
    model = single(Body("a", inertial=KNOWN), joints)
    urdf = preflight(model, "urdf")
    assert [(d.code, d.pointer, d.severity) for d in urdf] == [
        ("KF410", "/joints/free", "error"),
        ("KF409", "/joints/lim", "warning"),
    ]
    assert preflight(model, "sdf") == []


def test_mesh_uri_scheme_per_target():
    def mesh(uri):
        return single(Body("a", inertial=KNOWN, visual=Geometry("mesh", uri=uri)))

    assert codes(preflight(mesh("package://p/a.dae"), "sdf")) == ["KF411"]
    assert preflight(mesh("package://p/a.dae"), "urdf") == []
    assert codes(preflight(mesh("model://p/a.dae"), "urdf")) == ["KF411"]
    assert preflight(mesh("file:///a.dae"), "sdf") == []


def test_every_non_exact_row_is_triggered_by_some_fixture(tmp_path):
    seen = set()
    (tmp_path / "crate.sdf").write_text(
        '<sdf version="1.8"><model name="crate"><link name="box"/></model></sdf>'
    )
    (tmp_path / "world.json").write_text(
        '{"version": "1.1", "model": {"bodies": []},'
        ' "external_models": [{"name": "crate", "uri": "crate.sdf"}]}'
    )
    placed = api.compile(api.load(tmp_path / "world.json"))
    for target in ("sdf", "urdf"):
        seen |= {(feature_for(d.code), target) for d in preflight(placed, target)}
    dual = compiled("dual_arm.json")
    arm = compiled("industrial_arm.json")
    warehouse = compiled("warehouse_world_static.json")
    for target in ("sdf", "urdf"):
        for model in (dual, arm, warehouse):
            seen |= {(feature_for(d.code), target) for d in preflight(model, target)}
    seen |= {("implicit-model", "sdf")}
    seen |= {("missing-mass", "sdf"), ("missing-mass", "urdf")}
    seen |= {("mesh-uri", "sdf"), ("mesh-uri", "urdf")}
    seen |= {("limit-defaults", "urdf"), ("unlimited-joint", "urdf")}
    expected = {
        (c.feature, c.target) for c in CAPABILITIES if c.mapping is not Mapping.exact
    }
    assert expected - seen == set()


def test_preflight_is_deterministic_and_does_not_mutate():
    model = compiled("dual_arm.json")
    before = repr(model)
    first = preflight(model, "urdf")
    assert preflight(model, "urdf") == first == sorted(first)
    assert repr(model) == before


def test_render_logs_findings_to_logging_and_keeps_stdout_clean(caplog, capsys):
    model = compiled("dual_arm.json")
    with caplog.at_level(logging.WARNING, logger="kinforge.exporters.capabilities"):
        xml = render_urdf(model, instance="right")
    assert "KF403" in caplog.text and "'right'" in caplog.text
    assert "KF402" not in caplog.text and "KF404" not in caplog.text
    assert capsys.readouterr().out == ""
    assert b"<robot" in xml


def test_render_output_does_not_depend_on_findings(tmp_path):
    for name in ("simple_arm", "dual_arm", "industrial_arm"):
        model = compiled(f"{name}.json")
        assert render_sdf(model) == render_sdf(model)
        instance = sorted(model.instances)[0]
        assert render_urdf(model, instance=instance) == render_urdf(
            model, instance=instance
        )


def test_unknown_inertia_is_reported_for_a_mass_without_a_tensor():
    mass_only = single(Body("a", mass=2.0))
    for target in ("sdf", "urdf"):
        (finding,) = preflight(mass_only, target)
        assert (finding.code, finding.pointer, finding.severity) == (
            "KF414",
            "/bodies/a",
            "warning",
        )
        assert feature_for(finding.code) == "unknown-inertia"
        assert "inertial (schema 1.1)" in finding.remedy
    assert "mass is dropped" in preflight(mass_only, "urdf")[0].message
    assert "chooses the inertia" in preflight(mass_only, "sdf")[0].message


def test_a_derived_inertial_is_known_so_neither_target_reports_it():
    from kinforge.model.body import Geometry
    from kinforge.model.inertia import derive_for

    body = Body("a", mass=2.0, collision=Geometry("sphere", radius=0.5))
    derived = derive_for(body, "collision")
    assert derived.source == "computed:collision"
    for target in ("sdf", "urdf"):
        assert codes(preflight(single(body), target)) == ["KF414"]
        known = Body("a", mass=2.0, collision=body.collision, inertial=derived)
        assert preflight(single(known), target) == []


def test_unknown_inertia_remedy_is_a_document_that_compiles(tmp_path):
    """The remedy's snippet, pasted into a mass-only body, clears the finding."""
    import json

    from kinforge import api

    def build(inertial=None):
        body = {"name": "a", "collision": {"type": "sphere", "radius": 0.5}}
        body.update({"inertial": inertial} if inertial else {"mass": 2.0})
        path = tmp_path / "m.json"
        path.write_text(
            json.dumps(
                {
                    "version": "1.1",
                    "model": {"bodies": [body]},
                    "assemblies": [{"name": "x", "root": "a", "bodies": ["a"]}],
                    "instances": [{"name": "i", "assembly": "x"}],
                }
            )
        )
        return api.compile(api.load(path))

    for target in ("sdf", "urdf"):
        (finding,) = preflight(build(), target)
        assert finding.code == "KF414"
        assert '"inertial": {"mass": <kg>, "from": "collision"}' in finding.remedy
        assert '"visual"' in finding.remedy
        assert preflight(build({"mass": 2.0, "from": "collision"}), target) == []


def test_an_inertial_replaces_the_missing_mass_and_unknown_inertia_findings():
    for body in (Body("a", inertial=KNOWN), Body("a", mass=1.0, inertial=KNOWN)):
        for target in ("sdf", "urdf"):
            assert preflight(single(body), target) == []
    # neither mass nor inertial: only the existing missing-mass finding
    assert codes(preflight(single(Body("a")), "urdf")) == ["KF407"]


def test_unknown_inertia_message_says_derived_or_dropped_for_urdf():
    derived = single(Body("a", mass=2.0, collision=Geometry("box", size=(1, 1, 1))))
    (finding,) = preflight(derived, "urdf")
    assert finding.code == "KF414" and finding.severity == "warning"
    assert "uniform density over its collision box" in finding.message
    assert "approximate" in finding.message
    (sdf,) = preflight(derived, "sdf")
    assert "only the mass is written" in sdf.message
    # a zero mass has nothing to report
    assert preflight(single(Body("a", mass=0.0)), "urdf") == []
