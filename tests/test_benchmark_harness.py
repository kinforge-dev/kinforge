"""The scaling harness: families, the run records, censoring, the summary and the charts."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from benchmarks import families, plot, run  # noqa: E402
from kinforge.compiler.compiler_v1 import compile_v1  # noqa: E402
from kinforge.parser.loader import parse_object  # noqa: E402


@pytest.mark.parametrize("family", list(families.FAMILIES))
def test_families_are_reproducible_and_compile(family: str) -> None:
    first, second = families.generate(family, 12, 5), families.generate(family, 12, 5)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert compile_v1(parse_object(first)).instances


@pytest.mark.parametrize("family", list(families.FAMILIES))
def test_a_seed_changes_the_numbers_and_never_the_counts(family: str) -> None:
    first, second = families.generate(family, 12, 1), families.generate(family, 12, 2)
    assert first != second
    a, b = (compile_v1(parse_object(d)) for d in (first, second))
    assert [len(x.bodies) for x in (a, b)] == [len(a.bodies)] * 2
    assert len(a.joints) == len(b.joints) and len(a.instances) == len(b.instances)
    assert set(a.bodies) == set(b.bodies) and set(a.joints) == set(b.joints)


def test_sizes_mean_what_they_say() -> None:
    chain = compile_v1(parse_object(families.chain(20)))
    assert (len(chain.bodies), len(chain.joints)) == (21, 20)
    tree = compile_v1(parse_object(families.wide_tree(20, 3)))
    assert (len(tree.bodies), len(tree.joints)) == (21, 20)
    assert len(compile_v1(parse_object(families.dense_scene(7))).instances) == 7
    with pytest.raises(ValueError):
        families.wide_tree(5, 0)


def test_the_chain_has_the_shape_of_the_analysis_benchmark() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "benchmarks_analysis_fam", ROOT / "benchmarks" / "analysis.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    theirs, ours = module.chain(30), families.chain(30)
    assert [b["name"] for b in theirs["model"]["bodies"]] == [
        b["name"] for b in ours["model"]["bodies"]
    ]
    assert [
        (j["name"], j["parent"], j["child"]) for j in theirs["model"]["joints"]
    ] == [(j["name"], j["parent"], j["child"]) for j in ours["model"]["joints"]]
    assert theirs["assemblies"] == ours["assemblies"]


@pytest.mark.parametrize("family", ["chain", "wide_tree"])
@pytest.mark.parametrize("seed", [0, 1, 2, 3])
def test_sparse_families_stay_free_of_candidate_pairs_whatever_the_seed(
    family: str, seed: int
) -> None:
    from kinforge.analysis import world_bounds

    model = compile_v1(parse_object(families.generate(family, 80, seed)))
    assert world_bounds(model).candidates == ()


def test_a_denser_scene_has_more_candidate_pairs() -> None:
    def pairs(spacing: float) -> int:
        model = compile_v1(parse_object(families.dense_scene(60, 3, spacing)))
        from kinforge.analysis import world_bounds

        return len(world_bounds(model).candidates)

    assert pairs(0.1) > pairs(0.6) >= 0


@pytest.fixture(scope="module")
def records() -> list[dict[str, Any]]:
    env = run.environment()
    return [run.run_one("chain", n, seed=0, repeat=3, env=env) for n in (20, 40)] + [
        run.run_one("dense_scene", 30, seed=0, repeat=2, env=env)
    ]


def test_a_record_has_every_stage_with_ordered_spread_and_memory(
    records: list[dict[str, Any]],
) -> None:
    for record in records:
        assert record["format"] == run.FORMAT and record["censored"] is False
        assert set(record["stages"]) == set(run.STAGES)
        for stage in record["stages"].values():
            assert stage["runs"] == record["repeat"]
            assert 0 < stage["min_s"] <= stage["median_s"] <= stage["max_s"]
            assert stage["cold_s"] > 0 and stage["peak_mib"] > 0
        assert record["max_rss_mib"] > 0
        env = record["env"]
        assert {"platform", "python", "versions", "commit", "cpu_count"} <= set(env)
        assert {"pydantic", "defusedxml"} <= set(env["versions"])


def test_doubling_a_chain_doubles_the_work_counts(
    records: list[dict[str, Any]],
) -> None:
    small, large = records[0]["counts"], records[1]["counts"]
    assert (small["joints"], large["joints"]) == (20, 40)
    assert (small["emitted_links"], large["emitted_links"]) == (21, 41)
    assert small["candidate_pairs"] == large["candidate_pairs"] == 0
    # every pass over the model validates it a fixed number of times, whatever its size
    calls = [
        {k: v["validate_calls"] for k, v in r["stages"].items()} for r in records[:2]
    ]
    assert calls[0] == calls[1]
    assert calls[0]["render_sdf"] >= 1 and calls[0]["validate"] is None


def test_traversal_counts_double_with_the_chain_and_calls_do_not(
    records: list[dict[str, Any]],
) -> None:
    small, large = records[0], records[1]
    for key in ("edges_checked", "bodies_walked"):
        assert small["counts"][key] > 0
        assert large["counts"][key] / small["counts"][key] == pytest.approx(
            2.0, rel=0.05
        )
    for stage in run.STAGES:
        a, b = small["stages"][stage]["traversal"], large["stages"][stage]["traversal"]
        for call in ("graph_validations", "descendant_walks"):
            assert a[call] == b[call]
        assert b["edges_checked"] == a["edges_checked"] * 2 or a["edges_checked"] == 0
    # forward kinematics walks every body below the root once and checks the graph
    fk = large["stages"]["forward_kinematics"]["traversal"]
    assert fk["bodies_walked"] == large["counts"]["bodies"] - 1
    assert fk["edges_checked"] == large["counts"]["joints"] * fk["graph_validations"]


def test_dense_scenes_report_candidate_pairs_apart_from_time(
    records: list[dict[str, Any]],
) -> None:
    dense = records[2]
    assert dense["sparse"] is False and dense["counts"]["candidate_pairs"] > 0
    assert "candidate_pairs" not in dense["stages"]["broad_phase"]


def test_a_timeout_and_a_memory_ceiling_are_censored_never_zero() -> None:
    timed_out = run.run_one("chain", 20, timeout=0.01)
    assert timed_out["censored"] is True
    assert timed_out["limit"] == {"kind": "timeout", "value": 0.01, "unit": "s"}
    capped = run.run_one("chain", 20, max_rss_mib=1)
    assert capped["censored"] is True
    assert capped["limit"] == {"kind": "memory", "value": 1, "unit": "MiB"}
    for record in (timed_out, capped):
        assert record["stages"] is None and record["counts"] is None
        assert record["entities"] is None and record["max_rss_mib"] is None


def test_the_summary_shows_growth_and_censored_runs(
    records: list[dict[str, Any]],
) -> None:
    censored = run.run_one("chain", 80, timeout=0.01, env=records[0]["env"])
    text = run.summarize([*records, censored])
    assert "chain" in text and "dense_scene" in text
    assert "x" in text.splitlines()[3]  # a growth factor between 20 and 40
    assert "censored: timeout limit 0.01 s" in text


def test_the_command_appends_one_line_per_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "results.jsonl"
    args = ["--family", "chain", "--sizes", "10,20", "--repeat", "1", "--out", str(out)]
    assert run.main(args) == 0 and run.main(args) == 0
    lines = out.read_text().splitlines()
    assert len(lines) == 4
    assert [json.loads(line)["size"] for line in lines] == [10, 20, 10, 20]
    assert "chain" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        run.main(["--repeat", "0"])


def test_chart_series_use_measured_runs_only(records: list[dict[str, Any]]) -> None:
    censored = run.run_one("chain", 80, timeout=0.01, env=records[0]["env"])
    series = plot.time_series([*records, censored], "chain")
    assert set(series) == set(run.STAGES)
    assert [n for n, _ in series["compile"]] == [41, 81]  # entities of 20 and 40
    assert all(value > 0 for points in series.values() for _, value in points)
    memory = plot.memory_series(records, "chain")
    assert "process (peak RSS)" in memory
    assert plot.time_series(records, "wide_tree") == {}


def test_charts_are_written(tmp_path: Path, records: list[dict[str, Any]]) -> None:
    pytest.importorskip("matplotlib")
    results = tmp_path / "r.jsonl"
    results.write_text("".join(json.dumps(r) + "\n" for r in records))
    paths = plot.draw(plot.load(results), tmp_path / "charts")
    assert [p.name for p in paths] == ["scaling-time.png", "scaling-memory.png"]
    assert all(p.stat().st_size > 1000 for p in paths)


def test_a_line_that_is_not_a_record_is_an_error(tmp_path: Path) -> None:
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"format": "other"}\n')
    with pytest.raises(ValueError, match="bad.jsonl:1"):
        plot.load(bad)
    with pytest.raises(ValueError):
        plot.draw([], tmp_path)
