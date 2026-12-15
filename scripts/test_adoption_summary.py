"""Exercise the adoption summary with SYNTHETIC rows (no study has been run).

Every participant below is invented for the test. Nothing here is study data.
"""

import csv
import io
import json
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import TestCase

import adoption_summary as ads

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "docs" / "studies" / "adoption-results-template.csv"


def row(
    participant: str = "P01", workflow: str = "kinforge_json", **overrides: str
) -> dict[str, str]:
    """One synthetic row; override any column."""
    base = {
        "participant_id": participant,
        "independent_user": "true",
        "workflow": workflow,
        "workflow_order": "1",
        "kinforge_version": "1.1.4",
        "onboarding_s": "100",
        "task1_build_s": "200",
        "task1_completed": "true",
        "task2_revision_s": "150",
        "task2_completed": "true",
        "task3_diagnosis_s": "120",
        "task3_completed": "true",
        "censored": "false",
        "escaped_errors": "0",
        "validation_attempts": "3",
        "followup_status": "unknown",
        "second_revision_artifact": "none",
        "friction_tags": "",
    }
    return {**base, **overrides}


class SheetCase(TestCase):
    """A scratch folder and helpers to write a sheet and run the command."""

    def setUp(self) -> None:
        """Create the scratch folder."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def write(self, rows: list[dict[str, str]], header=ads.COLUMNS) -> Path:
        """Write a sheet with the given rows."""
        path = self.dir / "results.csv"
        buffer = io.StringIO()
        writer = csv.DictWriter(
            buffer, fieldnames=header, extrasaction="ignore", lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)
        path.write_text(buffer.getvalue(), encoding="utf-8")
        return path

    def summary(self, rows: list[dict[str, str]]) -> dict:
        """Summarize a sheet of rows."""
        return ads.summarize(ads.read_rows(self.write(rows)))

    def run_main(self, *args: str) -> tuple[int, str, str]:
        """Run the command; return status, stdout and stderr."""
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = ads.main(list(args))
        return code, out.getvalue(), err.getvalue()


class AcceptanceTests(SheetCase):
    """The three acceptance cases of the issue."""

    def test_no_participants_reports_no_evidence_and_the_next_experiment(self) -> None:
        """The blank template, and an empty file, give no numbers at all."""
        for path in (TEMPLATE, self.write([])):
            code, out, _ = self.run_main(str(path))
            self.assertEqual(code, 0)
            self.assertTrue(out.startswith("no evidence collected"))
            self.assertIn("Next experiment:", out)
            self.assertIn("issue #30", out)
            for word in ("%", "median", "rate", "0.00"):
                self.assertNotIn(word, out)
        self.assertEqual(ads.summarize([])["evidence"], "none")
        empty = self.dir / "empty.csv"
        empty.write_text("", encoding="utf-8")
        self.assertIn("no evidence collected", self.run_main(str(empty))[1])

    def test_a_participant_who_finished_only_the_first_trial_is_not_a_repeat_user(
        self,
    ) -> None:
        """Guided-session-only participants are out of the numerator and shown by follow-up state."""
        rows = [
            row(
                "P01", followup_status="completed", second_revision_artifact="verified"
            ),
            row("P02", followup_status="not_completed"),
            row("P03", followup_status="unknown"),
            row("P04", followup_status="completed"),  # says yes, shows no artifact
        ]
        repeat = self.summary(rows)["repeat_use"]
        self.assertEqual(
            (repeat["independent_participants"], repeat["verified_repeat_use"]), (4, 1)
        )
        self.assertEqual(repeat["ratio"], 0.25)
        self.assertEqual(
            repeat["followup"], {"completed": 2, "not_completed": 1, "unknown": 1}
        )
        # P02, P03 and P04 finished Tasks 1 to 3 and are not counted; P01 is.
        self.assertEqual(repeat["guided_session_only"]["count"], 3)
        self.assertEqual(
            repeat["guided_session_only"]["followup"],
            {"completed": 1, "not_completed": 1, "unknown": 1},
        )
        self.assertEqual(
            repeat["completed_followup_without_verified_artifact"], ["P04"]
        )
        text = ads.render_text(self.summary(rows))
        self.assertIn("verified repeat use: 1/4 (25%)", text)
        self.assertIn("finished the guided session only, not counted: 3", text)

    def test_unequal_task_success_is_shown_beside_the_speed(self) -> None:
        """A fast workflow that fails tasks does not look better: completion and errors come with it."""
        rows = [
            # manual: quick, but two of four never finish Task 3 and errors escape
            row(
                "P01",
                "manual",
                task3_completed="false",
                censored="true",
                escaped_errors="2",
                task3_diagnosis_s="900",
            ),
            row(
                "P02",
                "manual",
                task3_completed="false",
                censored="true",
                escaped_errors="1",
                task3_diagnosis_s="900",
            ),
            row("P03", "manual", task2_revision_s="60", task3_diagnosis_s="60"),
            row("P04", "manual", task2_revision_s="70", task3_diagnosis_s="70"),
            # structured: slower, all complete
            row("P01", "kinforge_json", task2_revision_s="300", workflow_order="2"),
            row("P02", "kinforge_json", task2_revision_s="320", workflow_order="2"),
            row("P03", "kinforge_json", task2_revision_s="340", workflow_order="2"),
            row("P04", "kinforge_json", task2_revision_s="360", workflow_order="2"),
        ]
        result = self.summary(rows)
        manual, structured = (
            result["workflows"]["manual"],
            result["workflows"]["kinforge_json"],
        )
        self.assertEqual(manual["completed"]["all_tasks"], 2)
        self.assertEqual(manual["completion_rate"]["all_tasks"], 0.5)
        self.assertEqual(manual["escaped_errors"]["total"], 3)
        self.assertEqual(manual["censored"], 2)  # censored rows stay in the denominator
        self.assertEqual(structured["completion_rate"]["all_tasks"], 1.0)
        self.assertEqual(structured["escaped_errors"]["total"], 0)
        # manual Task 2 times are 150, 150, 60 and 70 seconds: the median is 110 (and not 60)
        self.assertEqual(manual["times_s"]["task2_revision_s"]["median"], 110.0)
        self.assertEqual(structured["times_s"]["task2_revision_s"]["median"], 330.0)
        text = ads.render_text(result)
        self.assertIn("all three tasks completed 2/4 (50%)", text)
        self.assertIn("all three tasks completed 4/4 (100%)", text)
        self.assertIn("escaped errors 3", text)
        self.assertIn("range", text)  # small sample: the range is shown


class DetailTests(SheetCase):
    """Order effects, small samples, missing values, validation and the template itself."""

    def test_the_blank_template_matches_the_columns_and_the_protocol(self) -> None:
        """One header line, the same columns as the code, and the protocol document names it."""
        lines = TEMPLATE.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(tuple(lines[0].split(",")), ads.COLUMNS)
        study = (ROOT / "docs" / "adoption-study.md").read_text(encoding="utf-8")
        self.assertIn(",".join(ads.COLUMNS), study)  # the inline header stays the same
        self.assertIn("studies/adoption-results-template.csv", study)
        self.assertIn("adoption_summary.py", study)

    def test_metrics_are_pooled_and_split_by_workflow_position(self) -> None:
        """Second-pass familiarity shows: position 1 and 2 are summarized apart."""
        rows = [
            row("P01", "manual", workflow_order="1", task2_revision_s="200"),
            row("P01", "kinforge_json", workflow_order="2", task2_revision_s="100"),
            row("P02", "manual", workflow_order="2", task2_revision_s="150"),
            row("P02", "kinforge_json", workflow_order="1", task2_revision_s="250"),
        ]
        manual = self.summary(rows)["workflows"]["manual"]
        self.assertEqual(manual["times_s"]["task2_revision_s"]["median"], 175.0)
        self.assertEqual(
            manual["by_order"]["1"]["times_s"]["task2_revision_s"]["median"], 200.0
        )
        self.assertEqual(
            manual["by_order"]["2"]["times_s"]["task2_revision_s"]["median"], 150.0
        )
        self.assertEqual(
            manual["by_order"]["1"]["rows"] + manual["by_order"]["2"]["rows"], 2
        )

    def test_quartiles_need_two_values_and_a_small_sample_shows_the_range(self) -> None:
        """One value has a median and no IQR; below 15 participants the range is always printed."""
        result = self.summary([row("P01"), row("P02", task1_build_s="400")])
        task1 = result["workflows"]["kinforge_json"]["times_s"]["task1_build_s"]
        self.assertEqual(
            (task1["median"], task1["q1"], task1["q3"]), (300.0, 250.0, 350.0)
        )
        single = self.summary([row("P01")])["workflows"]["kinforge_json"]["times_s"][
            "task1_build_s"
        ]
        self.assertEqual(
            (single["median"], single["q1"], single["q3"]), (200.0, None, None)
        )
        self.assertTrue(result["small_sample"])
        self.assertIn("range 200 to 400", ads.render_text(result))
        many = [row(f"P{n:02d}", task1_build_s=str(100 + n)) for n in range(1, 16)]
        big = self.summary(many)
        self.assertFalse(big["small_sample"])
        self.assertNotIn(
            "range",
            ads.render_text(big)
            .split("Repeat use")[0]
            .split("task1_build_s:")[1]
            .split("\n")[0],
        )

    def test_na_onboarding_is_left_out_of_the_median_not_counted_as_zero(self) -> None:
        """A baseline that was already installed has no onboarding time."""
        result = self.summary(
            [
                row("P01", "manual", onboarding_s="NA"),
                row("P02", "manual", onboarding_s="60"),
            ]
        )
        onboarding = result["workflows"]["manual"]["times_s"]["onboarding_s"]
        self.assertEqual((onboarding["n"], onboarding["median"]), (1, 60.0))
        only_na = self.summary([row("P01", "manual", onboarding_s="NA")])
        self.assertEqual(
            only_na["workflows"]["manual"]["times_s"]["onboarding_s"]["n"], 0
        )
        self.assertIn("onboarding_s: no data", ads.render_text(only_na))

    def test_non_independent_participants_are_not_in_the_repeat_use_denominator(
        self,
    ) -> None:
        """A maintainer's second revision is not independent repeat use; a participant counts once."""
        rows = [
            row(
                "P01",
                independent_user="false",
                followup_status="completed",
                second_revision_artifact="verified",
            ),
            row(
                "P02", followup_status="completed", second_revision_artifact="verified"
            ),
            row(
                "P02",
                "manual",
                followup_status="completed",
                second_revision_artifact="verified",
            ),
        ]
        repeat = self.summary(rows)["repeat_use"]
        self.assertEqual(
            (
                repeat["enrolled_participants"],
                repeat["independent_participants"],
                repeat["verified_repeat_use"],
            ),
            (2, 1, 1),
        )
        self.assertEqual(repeat["non_independent_participants"], 1)
        self.assertEqual(repeat["ratio"], 1.0)

    def test_no_independent_participant_means_no_ratio(self) -> None:
        """A zero denominator is "not available", never 0% or 100%."""
        repeat = self.summary([row("P01", independent_user="false")])["repeat_use"]
        self.assertIsNone(repeat["ratio"])
        text = ads.render_text(self.summary([row("P01", independent_user="false")]))
        self.assertIn("n/a (no independent participants)", text)

    def test_bad_sheets_list_every_problem_with_its_line(self) -> None:
        """Wrong values, a duplicate row, a conflicting follow-up and an impossible artifact."""
        rows = [
            row("P01", workflow="telepathy"),
            row("P02", task1_build_s="fast"),
            row("P03", escaped_errors="-1", censored="maybe"),
            row("P04", onboarding_s="NA", task1_build_s="NA"),
            row("P05", followup_status="unknown", second_revision_artifact="verified"),
            row("P06", "manual"),
            row("P06", "manual"),
            row(
                "P07",
                "manual",
                followup_status="completed",
                second_revision_artifact="verified",
            ),
            row("P07", "kinforge_json", followup_status="not_completed"),
            row("X1"),
        ]
        path = self.write(rows)
        code, out, err = self.run_main(str(path))
        self.assertEqual((code, out), (2, ""))
        for needle in (
            "line 2: workflow",
            "line 3: task1_build_s",
            "line 4: escaped_errors",
            "line 4: censored",
            "line 5: task1_build_s",
            "line 6: second_revision_artifact is verified but followup_status is unknown",
            "line 8: P06 already has a manual row on line 7",
            "line 10: followup_status of P07",
            "line 11: participant_id",
        ):
            self.assertIn(needle, err)

    def test_a_changed_header_or_a_missing_file_is_refused(self) -> None:
        """The columns are the template's, in the template's order."""
        shuffled = self.write([row()], header=tuple(reversed(ads.COLUMNS)))
        code, _, err = self.run_main(str(shuffled))
        self.assertEqual(code, 2)
        self.assertIn("different order", err)
        short = self.write([row()], header=ads.COLUMNS[:-1])
        self.assertIn("missing: friction_tags", self.run_main(str(short))[2])
        self.assertEqual(self.run_main(str(self.dir / "absent.csv"))[0], 2)

    def test_json_output_is_complete_and_deterministic(self) -> None:
        """The same sheet gives the same bytes; the JSON carries the repeat-use numbers."""
        rows = [
            row(
                "P01", followup_status="completed", second_revision_artifact="verified"
            ),
            row("P02"),
        ]
        path = self.write(rows)
        first = self.run_main(str(path), "--format", "json")
        second = self.run_main(str(path), "--format", "json")
        self.assertEqual(first, second)
        data = json.loads(first[1])
        self.assertEqual(data["repeat_use"]["verified_repeat_use"], 1)
        self.assertEqual(data["workflows"]["kinforge_json"]["rows"], 2)
        self.assertIn("not a significance test", data["note"])
        empty = json.loads(self.run_main(str(TEMPLATE), "--format", "json")[1])
        self.assertEqual(
            (empty["evidence"], empty["message"]), ("none", "no evidence collected")
        )
