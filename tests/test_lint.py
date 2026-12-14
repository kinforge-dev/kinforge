"""Exercise built-in lint checks, source locations and rule configuration."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.errors import CompileError, SchemaValidationError, pointer
from kinforge.lint import RULES, load_config, run_rules
from kinforge.model.joint import JointLimits
from kinforge.parser.models_v1 import DocumentV1

DEFAULT_ENABLED = sum(rule.default_enabled for rule in RULES.values())

DUAL_ARM = Path(__file__).resolve().parents[1] / "examples" / "dual_arm.json"


@pytest.fixture
def model() -> CompiledModel:
    """Compile the clean dual-arm example with source pointers."""
    return compile_v1(DocumentV1.model_validate_json(DUAL_ARM.read_text()))


@pytest.mark.parametrize(
    "code,kind,key,changes,source,severity,message",
    [
        (
            "KFL501",
            "bodies",
            "left/base",
            {"mass": None},
            "/model/bodies/0",
            "warning",
            "SDF defaults to 1.0 kg and URDF omits mass",
        ),
        (
            "KFL502",
            "joints",
            "left/shoulder",
            {"limits": None},
            "/model/joints/0",
            "warning",
            "no position limits",
        ),
        (
            "KFL503",
            "joints",
            "left/shoulder",
            {"axis": (0.0, 0.0, 2.0)},
            "/model/joints/0",
            "warning",
            "norm 2",
        ),
        (
            "KFL504",
            "bodies",
            "left/base",
            {"collision": None},
            "/model/bodies/0",
            "warning",
            "no collision geometry",
        ),
        (
            "KFL505",
            "bodies",
            "left/arm_link",
            {"mass": 0.0},
            "/model/bodies/1",
            "error",
            "child of movable joint 'left/shoulder'",
        ),
        (
            "KFL506",
            "frames",
            "left/tool0",
            {"name": "left/ARM_LINK"},
            "/model/frames/0",
            "warning",
            "differs from body 'left/arm_link' only in case",
        ),
    ],
)
def test_builtin_rules(model, code, kind, key, changes, source, severity, message):
    """Each rule accepts the original input and detects its isolated defect."""
    rule = RULES[code]
    assert rule.code == code
    assert list(rule.check(model)) == []
    if kind == "frames":
        # Recompile the renamed frame to retain consistent membership and sources.
        data = json.loads(DUAL_ARM.read_text())
        data["model"]["frames"][0]["name"] = changes["name"].split("/")[-1]
        model = compile_v1(DocumentV1.model_validate(data))
        key = changes["name"]
    else:
        entities = getattr(model, kind)
        entities[key] = replace(entities[key], **changes)

    findings = list(rule.check(model))
    finding = next(item for item in findings if pointer(kind, key) in item.related)
    assert finding.pointer == source
    assert finding.severity == severity
    assert finding.remedy == rule.fix
    assert message in finding.message


def test_clean_report(model):
    """Report all enabled rules even when none finds a problem."""
    report = run_rules(model)
    assert report.findings == ()
    assert report.rules_evaluated == DEFAULT_ENABLED


def test_empty_limits_and_fallback_pointer(model):
    """Escape flattened keys in fallback pointers when locations are absent."""
    model.instances["left_arm"] = replace(model.instances["left_arm"], sources=None)
    model.joints["left/shoulder"] = replace(
        model.joints["left/shoulder"], limits=JointLimits()
    )
    (finding,) = run_rules(model).findings
    assert (finding.code, finding.pointer) == ("KFL502", "/joints/left~1shoulder")


def test_configuration(model):
    """Disable one rule and escalate a different rule."""
    model.bodies["left/base"] = replace(
        model.bodies["left/base"], mass=None, collision=None
    )
    report = run_rules(
        model,
        {"rules": {"KFL501": {"enabled": False}, "KFL504": {"severity": "error"}}},
    )
    assert report.rules_evaluated == DEFAULT_ENABLED - 1
    (finding,) = report.findings
    assert (finding.code, finding.severity) == ("KFL504", "error")


@pytest.mark.parametrize(
    "selector", ["left/base", "/bodies/left~1base", "/instances/0"]
)
def test_scoped_suppression(model, selector):
    """Suppress only one placement even when both share a template pointer."""
    for key in ("left/base", "right/base"):
        model.bodies[key] = replace(model.bodies[key], mass=None)
    report = run_rules(
        model,
        {
            "suppressions": [
                {"code": "KFL501", "selector": selector, "reason": "Static fixture"}
            ]
        },
    )
    (finding,) = report.findings
    assert finding.code == "KFL501"
    assert finding.pointer == "/model/bodies/0"
    assert "right/base" in finding.message


def test_stale_suppression(model):
    """Surface suppressions that no longer match a finding."""
    report = run_rules(
        model,
        {
            "suppressions": [
                {"code": "KFL501", "selector": "left/base", "reason": "Static fixture"}
            ]
        },
    )
    (finding,) = report.findings
    assert (finding.code, finding.pointer, finding.severity) == (
        "KFL500",
        "/suppressions/0",
        "warning",
    )


@pytest.mark.parametrize(
    "config,message",
    [
        ({"rules": {"KF201": {"enabled": False}}}, "Unknown lint rule 'KF201'"),
        ({"rules": {"KFL501": {"enabled": 1}}}, "Expected boolean enabled"),
        ({"rules": {"KFL501": {"severity": "info"}}}, "warning or error severity"),
        (
            {
                "suppressions": [
                    {"code": "KFL999", "selector": "left/base", "reason": "Test"}
                ]
            },
            "Unknown lint rule 'KFL999'",
        ),
        (
            {
                "suppressions": [
                    {"code": "KFL501", "selector": "left/base", "reason": " "}
                ]
            },
            "non-empty reason",
        ),
    ],
)
def test_invalid_config(model, config, message):
    """Reject unknown rules and invalid settings."""
    with pytest.raises(SchemaValidationError, match=message) as caught:
        run_rules(model, config)
    assert caught.value.diagnostics[0].code == "KF110"


def test_compile_errors_are_not_lint_findings():
    """Require a successful compile before applying lint settings."""
    data = json.loads(DUAL_ARM.read_text())
    data["model"]["joints"][0]["child"] = "missing_body"
    with pytest.raises(CompileError, match="KF201"):
        run_rules(
            compile_v1(DocumentV1.model_validate(data)),
            {"rules": {"KF201": {"enabled": False}}},
        )


def test_deterministic_order(model):
    """Order findings by Diagnostic fields even if dictionaries are reordered."""
    for key, body in model.bodies.items():
        model.bodies[key] = replace(body, mass=None, collision=None)
    original = run_rules(model)
    assert len(original.findings) == 8
    assert original.findings == tuple(sorted(original.findings))
    reordered = replace(
        model,
        bodies=dict(reversed(list(model.bodies.items()))),
        instances=dict(reversed(list(model.instances.items()))),
    )
    assert run_rules(reordered) == original


def strip(model, keys=None):
    for key, body in model.bodies.items():
        model.bodies[key] = replace(body, mass=None, collision=None)


def test_instance_name_is_a_selector(model):
    strip(model)
    everything = len(run_rules(model).findings)
    config = {
        "suppressions": [
            {"code": "KFL501", "selector": "left_arm", "reason": "Default mass"}
        ]
    }
    report = run_rules(model, config)
    assert [f.code for f in report.findings].count("KFL500") == 0
    assert len(report.findings) == everything - 2  # left/base and left/arm_link
    remaining = [f for f in report.findings if f.code == "KFL501"]
    assert remaining and all("right/" in f.message for f in remaining)


def test_unknown_instance_selector_is_stale(model):
    config = {
        "suppressions": [{"code": "KFL501", "selector": "nobody", "reason": "Test"}]
    }
    assert [f.code for f in run_rules(model, config).findings] == ["KFL500"]


def test_suppressing_a_disabled_rule_is_not_stale(model):
    config = {
        "rules": {"KFL501": {"enabled": False}},
        "suppressions": [
            {"code": "KFL501", "selector": "left/base", "reason": "Kept for later"}
        ],
    }
    report = run_rules(model, config)
    assert report.findings == ()
    assert report.rules_evaluated == DEFAULT_ENABLED - 1


def test_report_json_shape(model):
    strip(model)
    data = json.loads(run_rules(model).to_json())
    assert list(data) == sorted(data) == ["findings", "rules_evaluated", "version"]
    assert data["version"] == 1 and data["rules_evaluated"] == DEFAULT_ENABLED
    assert {"code", "message", "pointer", "related", "remedy", "severity"} <= set(
        data["findings"][0]
    )


def test_load_config(tmp_path):
    path = tmp_path / "lint.json"
    path.write_text('{"rules": {"KFL501": {"severity": "error"}}}')
    assert load_config(path) == {"rules": {"KFL501": {"severity": "error"}}}
    for text, code in (("{", "KF101"), ("[]", "KF110")):
        path.write_text(text)
        with pytest.raises(SchemaValidationError) as caught:
            load_config(path)
        assert caught.value.diagnostics[0].code == code
    with pytest.raises(SchemaValidationError) as caught:
        load_config(tmp_path / "missing.json")
    assert caught.value.diagnostics[0].code == "KF101"
