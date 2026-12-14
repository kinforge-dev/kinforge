"""Work-count regression tests for analysis stages; no timing is asserted."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.model.pose import Transform
from kinforge.parser.loader import load_document
from kinforge.review import diff
from kinforge.review.query import inspect_model

ROOT = Path(__file__).resolve().parents[1]


def _analysis() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "benchmarks_analysis", ROOT / "benchmarks" / "analysis.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


analysis = _analysis()


def _model(tmp_path: Path, family: str, size: int) -> tuple[Path, CompiledModel]:
    path = tmp_path / f"{family}{size}.json"
    path.write_text(json.dumps(analysis.GENERATORS[family](size)), encoding="utf-8")
    return path, compile_v1(load_document(path))  # type: ignore[arg-type]


def _count(monkeypatch: pytest.MonkeyPatch, owner: Any, name: str) -> list[int]:
    original = getattr(owner, name)
    calls = [0]

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        calls[0] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(owner, name, wrapper)
    return calls


def test_families_have_the_documented_shape(tmp_path: Path) -> None:
    for n in (1, 3, 5):
        _, cells = _model(tmp_path, "cells", n)
        assert len(cells.instances) == n
        assert (len(cells.bodies), len(cells.joints), len(cells.frames)) == (
            2 * n,
            n,
            2 * n,
        )
    for n in (10, 100):
        _, deep = _model(tmp_path, "chain", n)
        assert (len(deep.bodies), len(deep.joints)) == (n + 1, n)


@pytest.mark.parametrize(
    ("family", "sizes"), [("cells", (2, 4, 8)), ("chain", (10, 20, 40))]
)
def test_forward_kinematics_composes_each_edge_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, family: str, sizes: tuple[int, ...]
) -> None:
    for n in sizes:
        _, model = _model(tmp_path, family, n)
        validates = _count(monkeypatch, CompiledModel, "validate")
        composes = _count(monkeypatch, Transform, "compose")
        forward_kinematics(model)
        # two composes per joint (origin, motion) and one per attached frame
        assert composes[0] == 2 * len(model.joints) + len(model.frames)
        assert validates[0] == 1
        monkeypatch.undo()


@pytest.mark.parametrize(("family", "sizes"), [("cells", (2, 4)), ("chain", (20, 40))])
def test_inspect_model_work_grows_with_the_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, family: str, sizes: tuple[int, ...]
) -> None:
    counts = []
    for n in sizes:
        _, model = _model(tmp_path, family, n)
        validates = _count(monkeypatch, CompiledModel, "validate")
        members = _count(monkeypatch, CompiledModel, "members_for")
        inspect_model(model)
        counts.append((validates[0], members[0], len(model.instances)))
        monkeypatch.undo()
    (v1, m1, i1), (v2, m2, i2) = counts
    assert v1 == v2 == 1
    # members_for is called a fixed number of times per instance
    assert m1 * i2 == m2 * i1


def test_compare_visits_each_joint_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for n in (10, 20, 40):
        base, model = _model(tmp_path, "chain", n)
        head = tmp_path / f"head{n}.json"
        head.write_text(json.dumps(analysis.edited(analysis.chain(n))))
        compared = [0]
        original = diff._COMPARERS["joint"]

        def counting(
            c: Any, b: Any, h: Any, original: Any = original, seen: list[int] = compared
        ) -> None:
            seen[0] += 1
            original(c, b, h)

        monkeypatch.setitem(diff._COMPARERS, "joint", counting)
        result = diff.compare(base, head)
        assert compared[0] == len(model.joints)
        assert [c.kind for c in result.changes] == ["body"]
        monkeypatch.undo()


def test_lint_evaluates_each_rule_once_whatever_the_size(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from dataclasses import replace
    from types import MappingProxyType

    from kinforge import lint

    calls: dict[str, int] = {}

    def counting(code: str, check: Any) -> Any:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            calls[code] = calls.get(code, 0) + 1
            return check(*args, **kwargs)

        return wrapper

    wrapped = MappingProxyType(
        {c: replace(r, check=counting(c, r.check)) for c, r in lint.RULES.items()}
    )
    monkeypatch.setattr(lint, "RULES", wrapped)
    seen = []
    for n in (2, 8):
        calls.clear()
        _, model = _model(tmp_path, "cells", n)
        report = lint.run_rules(model)
        seen.append(dict(calls))
        assert set(calls.values()) == {1}  # one pass over the model per rule
        assert report.rules_evaluated == len(calls)
    assert seen[0] == seen[1]


def test_impact_scans_the_joints_a_fixed_number_of_times(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from kinforge.review.impact import analyze

    class CountingDict(dict):  # type: ignore[type-arg]
        scans = 0

        def values(self) -> Any:
            type(self).scans += 1
            return super().values()

    def chain_document(n: int, shift: float = 0.0) -> dict[str, Any]:
        doc = analysis.chain(n)
        doc["model"]["joints"][0]["origin"]["xyz"][2] += shift
        return doc

    scans = {}
    for n in (20, 40):
        base, head = tmp_path / f"b{n}.json", tmp_path / f"h{n}.json"
        base.write_text(json.dumps(chain_document(n)))
        head.write_text(json.dumps(chain_document(n, 0.05)))
        result = diff.compare(base, head)
        for model in (result.base, result.head):
            model.joints = CountingDict(model.joints)
        CountingDict.scans = 0
        impact = analyze(result)
        scans[n] = CountingDict.scans
        assert len(impact.impacts) == n  # every body below the moved joint
    # a scan per impacted entity would make the second count about twice the first
    assert scans[20] == scans[40] <= 40


def test_cli_prints_growth_per_doubling(capsys: pytest.CaptureFixture[str]) -> None:
    status = analysis.main(["--family", "chain", "--sizes", "10,20", "--repeat", "1"])
    out = capsys.readouterr().out
    assert status == 0
    for stage in ("load", "compile", "fk", "inspect", "compare"):
        assert stage in out
    assert "x" in out.splitlines()[-1]
