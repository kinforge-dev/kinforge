"""The three acceptance rows of #30, and the guards around the benchmark analysis."""

import contextlib
import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

import analyze_benchmark as bench

ROOT = Path(__file__).resolve().parent.parent
WORKCELL = ROOT / "benchmarks" / "workcell"
HEADER = list(bench.COLUMNS)


def answer(task, variant):
    ref = bench.REFERENCE[(task, variant)]
    return json.dumps(
        {k: list(v) if isinstance(v, tuple) else v for k, v in ref.items()}
    )


def row(
    who,
    tool,
    task,
    seconds,
    success="true",
    kind=None,
    order="AB",
    setup=300,
    reported=None,
):
    kind = kind or ("none" if success == "true" else "pose_mismatch")
    cells = [who, tool, task, order, setup, seconds, success, kind]
    return cells + ([reported] if reported is not None else [])


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write(self, rows, header=HEADER, name="runs.csv"):
        path = Path(self.dir.name) / name
        with path.open("w", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(header)
            writer.writerows(rows)
        return path

    def analyze(self, rows, header=HEADER):
        return bench.analyze(bench.read_runs(self.write(rows, header)))

    def run_main(self, path, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = bench.main([str(path), *args])
        return status, out.getvalue(), err.getvalue()


class AcceptanceRows(Case):
    def test_identical_paired_timings_have_zero_median_improvement(self):
        rows = []
        for who in ("P01", "P02", "P03"):
            for task in bench.TASKS:
                rows += [row(who, "sdf", task, 200), row(who, "kinforge", task, 200)]
        result = self.analyze(rows)
        self.assertEqual(result["median_reduction_percent"], 0.0)
        self.assertEqual(result["median_paired_difference_seconds"], 0.0)
        self.assertEqual(result["pairs"]["complete"], 12)

    def test_a_missing_or_failed_baseline_is_incomplete_never_zero(self):
        rows = [
            row("P01", "kinforge", "rotate_base", 100),  # baseline missing
            row("P02", "sdf", "rotate_base", 400, "false", "abandoned"),
            row("P02", "kinforge", "rotate_base", 100),  # baseline failed
            row("P03", "sdf", "rotate_base", 300),
            row("P03", "kinforge", "rotate_base", 100),
        ]
        result = self.analyze(rows)
        pairs = {p["participant"]: p for p in result["pairs"]["details"]}
        self.assertEqual(pairs["P01"]["status"], "incomplete")
        self.assertEqual(pairs["P01"]["reasons"], ["baseline run missing"])
        self.assertEqual(pairs["P02"]["status"], "incomplete")
        self.assertIn("baseline run failed (abandoned)", pairs["P02"]["reasons"][0])
        for who in ("P01", "P02"):
            self.assertIsNone(pairs[who]["difference_seconds"])
            self.assertIsNone(pairs[who]["reduction_percent"])
        # Only the complete pair feeds the statistics: 300 -> 100 is a 66.7 % cut.
        self.assertEqual(
            (result["pairs"]["complete"], result["pairs"]["incomplete"]), (1, 2)
        )
        self.assertAlmostEqual(result["median_reduction_percent"], 200 / 3)
        self.assertEqual(result["median_paired_difference_seconds"], 200)

    def test_a_wrong_final_tool_location_is_unsuccessful_whatever_the_speed(self):
        right = json.loads(answer("add_second_arm", 1))
        wrong = {**right, "right/tool0@world": [2.0, 0.0, 0.35]}  # 0.1 m too high
        self.assertEqual(bench.score_answer("add_second_arm", 1, right), (True, []))
        ok, problems = bench.score_answer("add_second_arm", 1, wrong)
        self.assertFalse(ok)
        self.assertIn("right/tool0@world", problems[0])
        rows = [
            row(
                "P01",
                "sdf",
                "add_second_arm",
                300,
                reported=answer("add_second_arm", 1),
            ),
            # recorded as a success, fastest in the file, but the answer is wrong
            row(
                "P01",
                "kinforge",
                "add_second_arm",
                20,
                reported=json.dumps(wrong),
                order="AB",
            ),
        ]
        result = self.analyze(rows, HEADER + ["reported"])
        (pair,) = result["pairs"]["details"]
        self.assertEqual(pair["status"], "incomplete")
        self.assertIn("rescored_wrong_answer", pair["reasons"][0])
        self.assertIsNone(result["median_reduction_percent"])
        (flag,) = result["disagreements"]
        self.assertEqual(
            (flag["recorded_success"], flag["rescored_success"]), (True, False)
        )


class Scoring(unittest.TestCase):
    def test_the_second_pass_uses_the_isomorphic_variant(self):
        self.assertEqual(bench.pass_of("sdf", "AB"), 1)
        self.assertEqual(bench.pass_of("kinforge", "AB"), 2)
        self.assertEqual(bench.pass_of("kinforge", "BA"), 1)
        self.assertEqual(bench.pass_of("xacro", "BA"), 2)
        pass_one = json.loads(answer("add_second_arm", 1))
        self.assertFalse(bench.score_answer("add_second_arm", 2, pass_one)[0])

    def test_tolerance_names_and_angles(self):
        base = json.loads(answer("rotate_base", 1))
        near = {**base, "right/marker@world": [1.6 + 9e-7, 0.0, 0.0]}
        far = {**base, "right/marker@world": [1.6 + 2e-6, 0.0, 0.0]}
        self.assertTrue(bench.score_answer("rotate_base", 1, near)[0])
        self.assertFalse(bench.score_answer("rotate_base", 1, far)[0])
        # +pi and -pi are the same relative yaw
        self.assertTrue(
            bench.score_answer(
                "rotate_base",
                1,
                {**base, "right/marker@left/marker.yaw": -3.141592653589793},
            )[0]
        )
        self.assertFalse(
            bench.score_answer(
                "rotate_base", 1, {**base, "right/marker@left/marker.yaw": 0.0}
            )[0]
        )
        self.assertFalse(
            bench.score_answer(
                "rotate_base", 1, {k: v for k, v in base.items() if "yaw" not in k}
            )[0]
        )
        names = {"element": "marker", "target": "missing_base"}
        self.assertTrue(bench.score_answer("locate_broken_endpoint", 1, names)[0])
        self.assertFalse(
            bench.score_answer(
                "locate_broken_endpoint", 1, {**names, "target": "base"}
            )[0]
        )
        self.assertFalse(
            bench.score_answer("add_second_arm", 1, {"right/marker@world": "x"})[0]
        )
        self.assertFalse(
            bench.score_answer(
                "add_second_arm", 1, {"right/marker@world": [True, 0, 0]}
            )[0]
        )
        self.assertFalse(bench.score_answer("nonsense", 1, {})[0])


class Statistics(Case):
    def test_medians_pairs_and_errors(self):
        rows = [
            row("P01", "sdf", "rotate_base", 200, setup=100),
            row("P01", "kinforge", "rotate_base", 100, setup=60),
            row("P02", "sdf", "rotate_base", 400, order="BA", setup=300),
            row("P02", "kinforge", "rotate_base", 300, order="BA", setup=90),
            row("P03", "sdf", "rotate_base", 600, setup=200),
            row(
                "P03",
                "kinforge",
                "rotate_base",
                100,
                "false",
                "frame_confusion",
                setup=80,
            ),
        ]
        result = self.analyze(rows)
        self.assertEqual(
            result["setup_seconds"]["sdf"], {"n": 3, "median_seconds": 200}
        )
        self.assertEqual(result["setup_seconds"]["kinforge"]["median_seconds"], 80)
        self.assertEqual(
            result["task_seconds"]["rotate_base"]["sdf"]["median_seconds"], 400
        )
        self.assertEqual(result["errors"], {"frame_confusion": 1})
        self.assertEqual(result["median_paired_difference_seconds"], 100)  # 100 and 100
        self.assertEqual(result["reduction_pairs"], 2)
        self.assertAlmostEqual(result["median_reduction_percent"], (50 + 25) / 2)
        self.assertEqual(result["participants"], 3)

    def test_a_zero_baseline_time_is_refused_and_an_empty_time_is_missing(self):
        with self.assertRaises(bench.InputError):
            self.analyze([row("P01", "sdf", "rotate_base", 0)])
        rows = [
            row("P01", "sdf", "rotate_base", ""),
            row("P01", "kinforge", "rotate_base", 90),
        ]
        (pair,) = self.analyze(rows)["pairs"]["details"]
        self.assertEqual(pair["status"], "incomplete")
        self.assertEqual(pair["reasons"], ["baseline run has no time"])

    def test_text_report_shows_incomplete_pairs_and_disagreements(self):
        path = WORKCELL / "synthetic.csv"
        text = bench.render_text(bench.analyze(bench.read_runs(path)))
        self.assertIn("Incomplete pairs (never counted as zero)", text)
        self.assertIn("recorded True, re-scored False", text)


class Validation(Case):
    def problems(self, rows, header=HEADER):
        with self.assertRaises(bench.InputError) as caught:
            bench.read_runs(self.write(rows, header))
        return str(caught.exception)

    def test_bad_values_are_all_reported_with_their_lines(self):
        text = self.problems(
            [
                row("P01", "excel", "rotate_base", 100),
                row("P02", "sdf", "paint_wall", 100),
                row("P03", "sdf", "rotate_base", -5),
                row("P04", "sdf", "rotate_base", "fast"),
                row("P05", "sdf", "rotate_base", 100, "maybe"),
                row("P06", "sdf", "rotate_base", 100, "false", "none"),
                row("P07", "sdf", "rotate_base", 100, "true", "abandoned"),
                row("P08", "sdf", "rotate_base", 100, order="XY"),
            ]
        )
        for fragment in (
            "line 2: tool 'excel'",
            "line 3: task 'paint_wall'",
            "line 4: task_seconds is negative",
            "line 5: task_seconds 'fast' is not a number",
            "line 6: success 'maybe'",
            "line 7: error_kind must be none exactly when success is true",
            "line 8: error_kind must be none exactly when success is true",
            "line 9: order 'XY'",
        ):
            self.assertIn(fragment, text)

    def test_duplicates_and_inconsistent_participants_are_refused(self):
        text = self.problems(
            [
                row("P01", "sdf", "rotate_base", 100),
                row("P01", "sdf", "rotate_base", 120),
                row("P01", "xacro", "add_second_arm", 100),
                row("P01", "kinforge", "add_second_arm", 100, order="BA"),
                row("P01", "kinforge", "rotate_base", 100, setup=1),
            ]
        )
        self.assertIn("duplicate of line 2", text)
        self.assertIn("more than one baseline tool", text)
        self.assertIn("more than one order", text)
        self.assertIn("setup_seconds differs", text)

    def test_the_columns_and_the_reported_json_are_checked(self):
        self.assertIn("columns must be", self.problems([], HEADER[:-1]))
        self.assertIn("unknown ['extra']", self.problems([], HEADER + ["extra"]))
        text = self.problems(
            [
                row("P01", "sdf", "rotate_base", 100, reported="{nope"),
                row("P02", "sdf", "rotate_base", 100, reported="[1]"),
            ],
            HEADER + ["reported"],
        )
        self.assertIn("reported is not JSON", text)
        self.assertIn("reported must be a JSON object", text)

    def test_both_header_shapes_are_accepted(self):
        eight = self.analyze([row("P01", "sdf", "rotate_base", 100)])
        self.assertFalse(eight["synthetic"])
        ten = [row("SYN01", "sdf", "rotate_base", 100, reported="") + ["true"]]
        result = self.analyze(ten, HEADER + ["reported", "synthetic"])
        self.assertTrue(result["synthetic"])


class SyntheticGuard(Case):
    def test_synthetic_rows_print_the_banner_and_never_mix_with_real_ones(self):
        header = HEADER + ["reported", "synthetic"]
        synthetic = self.write(
            [row("SYN01", "sdf", "rotate_base", 100, reported="") + ["true"]], header
        )
        status, out, _ = self.run_main(synthetic)
        self.assertEqual(status, 0)
        self.assertEqual(out.count(bench.BANNER), 2)
        self.assertEqual(
            json.loads(self.run_main(synthetic, "--json")[1])["banner"], bench.BANNER
        )
        mixed = self.write(
            [
                row("SYN01", "sdf", "rotate_base", 100, reported="") + ["true"],
                row("P02", "sdf", "rotate_base", 100, reported="") + ["false"],
            ],
            header,
            name="mixed.csv",
        )
        status, out, err = self.run_main(mixed)
        self.assertEqual((status, out), (2, ""))
        self.assertIn("mixes synthetic and real rows", err)


class SyntheticIds(Case):
    def refused(self, rows, header, name="runs.csv"):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = bench.main([str(self.write(rows, header, name=name))])
        self.assertEqual((status, out.getvalue()), (2, ""))
        return err.getvalue()

    def test_a_synthetic_row_needs_a_syn_id_and_a_syn_id_needs_the_mark(self):
        header = HEADER + ["reported", "synthetic"]
        text = self.refused(
            [row("P01", "sdf", "rotate_base", 100, reported="") + ["true"]], header
        )
        self.assertIn("a synthetic row needs a participant_id starting SYN", text)
        text = self.refused(
            [row("SYN01", "sdf", "rotate_base", 100, reported="") + ["false"]], header
        )
        self.assertIn("reserved for synthetic rows", text)

    def test_dropping_the_optional_columns_cannot_make_synthetic_rows_look_real(self):
        text = (WORKCELL / "synthetic.csv").read_text().splitlines()
        stripped = [",".join(line.split(",")[:8]) for line in text]
        self.assertTrue(
            all(line.startswith(("participant_id", "SYN")) for line in stripped)
        )
        path = Path(self.dir.name) / "results.csv"
        path.write_text("\n".join(stripped) + "\n")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = bench.main([str(path)])
        self.assertEqual((status, out.getvalue()), (2, ""))
        self.assertIn("reserved for synthetic rows", err.getvalue())

    def test_a_file_named_synthetic_without_the_column_is_refused(self):
        text = self.refused(
            [row("SYN01", "sdf", "rotate_base", 100)],
            HEADER,
            name="synthetic_extra.csv",
        )
        self.assertIn("needs the synthetic column", text)


class Unverified(Case):
    def test_a_success_without_reported_answers_is_listed_not_trusted_silently(self):
        rows = [
            row("P01", "sdf", "rotate_base", 300),
            row("P01", "kinforge", "rotate_base", 100),
            row("P02", "sdf", "rotate_base", 300, reported=answer("rotate_base", 1)),
            row(
                "P02", "kinforge", "rotate_base", 100, reported=answer("rotate_base", 2)
            ),
        ]
        result = self.analyze(rows, HEADER + ["reported"])
        self.assertEqual(
            [(u["participant"], u["tool"]) for u in result["unverified_successes"]],
            [("P01", "sdf"), ("P01", "kinforge")],
        )
        self.assertEqual(result["pairs"]["complete"], 2)
        self.assertEqual(result["complete_pairs_with_unverified"], 1)
        text = bench.render_text(result)
        self.assertIn(
            "2 success(es) have no reported answers (unverified; 1 complete pair(s)",
            text,
        )
        self.assertIn("line 2 P01 sdf rotate_base", text)
        # a failed run without answers is a failure, not an unverified success
        failed = self.analyze(
            [row("P01", "sdf", "rotate_base", 300, "false", "abandoned")]
        )
        self.assertEqual(failed["unverified_successes"], [])

    def test_the_shipped_synthetic_file_has_every_success_checked(self):
        result = bench.analyze(bench.read_runs(WORKCELL / "synthetic.csv"))
        self.assertEqual(result["unverified_successes"], [])


class SetupAndEncoding(Case):
    def test_a_setup_of_zero_is_a_value_not_a_missing_one(self):
        rows = [
            row("P01", "sdf", "rotate_base", 100, setup=0),
            row("P02", "sdf", "rotate_base", 100, setup=60),
        ]
        self.assertEqual(
            self.analyze(rows)["setup_seconds"]["sdf"], {"n": 2, "median_seconds": 30}
        )

    def test_an_excel_utf8_byte_order_mark_is_accepted(self):
        path = self.write([row("P01", "sdf", "rotate_base", 100)])
        path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
        self.assertEqual(len(bench.read_runs(path)), 1)

    def test_participants_with_a_complete_pair_are_counted(self):
        rows = [row("P01", "sdf", t, 200) for t in bench.TASKS] + [
            row("P01", "kinforge", t, 100) for t in bench.TASKS
        ]
        result = self.analyze(rows)
        self.assertEqual(
            (result["reduction_pairs"], result["participants_with_complete_pair"]),
            (4, 1),
        )


class Shipped(unittest.TestCase):
    def test_results_csv_is_header_only_and_has_the_protocol_columns(self):
        lines = (WORKCELL / "results.csv").read_text().splitlines()
        self.assertEqual(lines, [",".join(bench.COLUMNS)])

    def test_every_synthetic_row_is_marked_and_the_file_analyses(self):
        with (WORKCELL / "synthetic.csv").open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertGreater(len(rows), 40)
        self.assertEqual({r["synthetic"] for r in rows}, {"true"})
        result = bench.analyze(bench.read_runs(WORKCELL / "synthetic.csv"))
        self.assertEqual(result["banner"], bench.BANNER)
        self.assertEqual(result["pairs"]["incomplete"], 4)
        self.assertEqual(len(result["disagreements"]), 1)

    def test_the_empty_sheet_analyses_to_nothing(self):
        result = bench.analyze(bench.read_runs(WORKCELL / "results.csv"))
        self.assertEqual((result["runs"], result["pairs"]["total"]), (0, 0))
        self.assertIsNone(result["median_reduction_percent"])
        self.assertIsNone(result["banner"])

    def test_a_missing_file_is_exit_2(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = bench.main(["/nonexistent/results.csv"])
        self.assertEqual(status, 2)


if __name__ == "__main__":
    unittest.main()
