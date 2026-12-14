"""Exercise the conformance report merge with small manifests and result files."""

import json
import shutil
import tempfile
from pathlib import Path
from unittest import TestCase

import conformance_report as report

MANIFEST = {
    "version": 1,
    "cases": [
        {
            "id": "arm",
            "input": "examples/arm.json",
            "state": "zero",
            "targets": {"sdf": {}, "urdf": {}},
            "exclusions": [],
        },
        {
            "id": "pedestal",
            "input": "examples/pedestal.json",
            "state": "zero",
            "targets": {"sdf": {}, "urdf": {"unsupported": "no static flag in URDF"}},
            "exclusions": [
                {
                    "target": "urdf",
                    "feature": "static placement",
                    "reason": "no equivalent",
                }
            ],
        },
    ],
}


def entry(status="passed", translation=1e-10, angle=1e-12, tolerance=1e-9):
    return {
        "status": status,
        "translation_error_m": translation,
        "angle_error_rad": angle,
        "tolerance_translation_m": tolerance,
        "tolerance_angle_rad": 1e-9,
        "detail": "",
    }


class ReportTests(TestCase):
    """Statuses, the chart, validation and the manifest."""

    def setUp(self) -> None:
        """Create a folder with a manifest and room for reports."""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.manifest_path = self.dir / "manifest.json"
        self.manifest_path.write_text(json.dumps(MANIFEST), encoding="utf-8")

    def write(self, target, cases, tools=None):
        """Write one target report."""
        data = {"version": 1, "target": target, "tools": tools or {}, "cases": cases}
        (self.dir / f"conformance-{target}.json").write_text(json.dumps(data))

    def render(self) -> str:
        """Render the page for the files in the folder."""
        manifest = report.load_manifest(self.manifest_path)
        return report.render(manifest, report.collect(self.dir, manifest))

    def test_a_missing_report_is_untested_never_passed(self) -> None:
        """With no files every case on every target is untested or unsupported."""
        text = self.render()
        self.assertIn("| arm | `examples/arm.json` | untested | untested |", text)
        self.assertIn(
            "| pedestal | `examples/pedestal.json` | untested | unsupported |", text
        )
        rows = [line for line in text.splitlines() if line.startswith("| arm |")]
        self.assertNotIn("passed", rows[0])
        self.assertIn("no report (untested)", text)
        self.assertIn("No measured results", text)

    def test_results_fill_the_table_and_the_chart(self) -> None:
        """Passed and failed outcomes carry their errors; the chart shows a share."""
        self.write("urdf", {"arm": entry(translation=5e-10)}, {"pinocchio": "4.1.0"})
        self.write("sdf", {"arm": entry("failed", translation=3e-9)})
        text = self.render()
        self.assertIn("passed (5.0e-10 m, 1.0e-12 rad)", text)
        self.assertIn("failed (3.0e-09 m, 1.0e-12 rad)", text)
        self.assertIn("pinocchio 4.1.0", text)
        self.assertIn(
            "arm             urdf [############............]  50.000% of 1e-09 m", text
        )
        self.assertIn("EXCEEDS", text)

    def test_skipped_is_not_counted_as_measured(self) -> None:
        """A skipped result is labelled skipped and draws no bar."""
        self.write("urdf", {"arm": {"status": "skipped"}})
        text = self.render()
        self.assertIn("| skipped |", text)
        self.assertIn("No measured results", text)

    def test_exclusions_are_listed_with_their_rationale(self) -> None:
        """Every documented difference appears in its own table."""
        self.assertIn(
            "| pedestal | urdf | static placement | no equivalent |", self.render()
        )

    def test_bad_reports_are_errors_that_name_the_file(self) -> None:
        """Unknown case, bad status, bad number, bad JSON and wrong version."""
        manifest = report.load_manifest(self.manifest_path)
        cases = [
            ({"nope": entry()}, "not in the manifest"),
            ({"arm": entry("great")}, "status must be"),
            ({"arm": entry(translation=-1.0)}, "finite number >= 0"),
            ({"arm": entry(translation="x")}, "number or null"),
        ]
        for body, message in cases:
            self.write("urdf", body)
            with self.assertRaisesRegex(report.ReportError, message):
                report.load_report(self.dir / "conformance-urdf.json", manifest)
        (self.dir / "conformance-urdf.json").write_text("{")
        with self.assertRaisesRegex(report.ReportError, "cannot read"):
            report.load_report(self.dir / "conformance-urdf.json", manifest)
        (self.dir / "conformance-urdf.json").write_text('{"version": 2}')
        with self.assertRaisesRegex(report.ReportError, "expected version 1"):
            report.load_report(self.dir / "conformance-urdf.json", manifest)

    def test_manifest_is_validated(self) -> None:
        """A duplicate case or an unknown target is refused."""
        bad = json.loads(json.dumps(MANIFEST))
        bad["cases"].append(bad["cases"][0])
        self.manifest_path.write_text(json.dumps(bad))
        with self.assertRaisesRegex(report.ReportError, "duplicate case"):
            report.load_manifest(self.manifest_path)
        bad = json.loads(json.dumps(MANIFEST))
        bad["cases"][0]["targets"]["mjcf"] = {}
        self.manifest_path.write_text(json.dumps(bad))
        with self.assertRaisesRegex(report.ReportError, "unknown target"):
            report.load_manifest(self.manifest_path)

    def test_command_line_writes_a_file_and_reports_errors_with_status_1(self) -> None:
        """``--out`` writes; a bad report exits 1 and prints the reason."""
        self.write("urdf", {"arm": entry()})
        out = self.dir / "page.md"
        args = ["--reports", str(self.dir), "--manifest", str(self.manifest_path)]
        self.assertEqual(report.main([*args, "--out", str(out)]), 0)
        self.assertIn("# Conformance results", out.read_text(encoding="utf-8"))
        self.write("urdf", {"ghost": entry()})
        self.assertEqual(report.main([*args, "--out", str(out)]), 1)

    def test_update_manifest_refreshes_poses_from_kinematics(self) -> None:
        """The refresh writes one marker per frame and is stable on a second run."""
        copy = self.dir / "real.json"
        shutil.copy(report.MANIFEST, copy)
        self.assertEqual(report.update_manifest(copy), False)
        data = json.loads(copy.read_text())
        data["cases"][0]["markers"] = {}
        copy.write_text(json.dumps(data))
        self.assertTrue(report.update_manifest(copy))
        self.assertFalse(report.update_manifest(copy))
