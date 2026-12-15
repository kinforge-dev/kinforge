"""Check the structure of docs/assessment.md and the comparison material it links."""

import re
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
ASSESSMENT = ROOT / "docs" / "assessment.md"
COMPARISONS = ROOT / "docs" / "assessment" / "comparisons"
STATUSES = {"Verified", "Contradicted", "Partial", "Unassessed"}
LEGACY = {"Broken", "Missing", "Unknown"}  # the baseline's words, no longer statuses
DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
PERMALINK = re.compile(
    r"https://github\.com/kinforge-dev/kinforge/(?:pull/\d+|issues/\d+|commit/[0-9a-f]{40}"
    r"|blob/[0-9a-f]{40}/)"
)
SCORE = re.compile(
    r"(?i)\b(?:overall|total|aggregate|average|combined)\s+(?:score|rating|grade)\b"
    r"|\b\d+(?:\.\d+)?\s*/\s*(?:5|10|100)\b|\b(?:score|rating)\s*[:=]\s*\d"
)


def split(line: str) -> list[str]:
    """The cells of one Markdown table row."""
    return [cell.strip() for cell in line.strip().strip("|").split(" | ")]


def tables(text: str) -> list[tuple[list[str], list[list[str]]]]:
    """Every table as (header cells, data rows)."""
    found, lines, i = [], text.splitlines(), 0
    while i < len(lines):
        if (
            lines[i].startswith("|")
            and i + 1 < len(lines)
            and re.match(r"^\|[\s:|-]+\|$", lines[i + 1])
        ):
            header, rows, i = split(lines[i]), [], i + 2
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(split(lines[i]))
                i += 1
            found.append((header, rows))
        else:
            i += 1
    return found


def status_of(cell: str) -> str:
    return cell.replace("*", "").strip()


class AssessmentTests(TestCase):
    """Rows, statuses, dates, permalinks and the absence of a score."""

    @classmethod
    def setUpClass(cls) -> None:
        """Read the assessment once."""
        cls.text = ASSESSMENT.read_text(encoding="utf-8")
        cls.status_tables = [
            (header, rows) for header, rows in tables(cls.text) if "Status" in header
        ]

    def test_there_are_a_summary_row_per_category_and_sub_claim_rows(self) -> None:
        """Six categories, and a table of sub-claims under each of them."""
        summary = [t for t in self.status_tables if "Reviewer" in t[0]]
        self.assertEqual(len(summary), 1)
        self.assertEqual(len(summary[0][1]), 6)
        sub = [t for t in self.status_tables if "Sub-claim" in t[0]]
        self.assertEqual(len(sub), 6)
        self.assertTrue(all(len(rows) >= 2 for _, rows in sub))

    def test_every_row_has_an_allowed_status(self) -> None:
        """Only the four statuses, never the baseline's old words."""
        for header, rows in self.status_tables:
            index = header.index("Status")
            for row in rows:
                with self.subTest(row=row[0][:60]):
                    self.assertIn(status_of(row[index]), STATUSES)
                    self.assertTrue(
                        set(status_of(row[index]).split()).isdisjoint(LEGACY)
                    )

    def test_every_row_has_a_review_date(self) -> None:
        """A date column, filled in with an ISO date, on the summary and on each sub-claim."""
        for header, rows in self.status_tables:
            column = "Reviewed" if "Reviewed" in header else None
            self.assertIsNotNone(column, header)
            index = header.index("Reviewed")
            for row in rows:
                with self.subTest(row=row[0][:60]):
                    self.assertRegex(row[index], DATE)

    def test_every_row_links_at_least_one_permalink(self) -> None:
        """A pull request, an issue, a commit or a blob at a commit: something that does not move."""
        for _, rows in self.status_tables:
            for row in rows:
                with self.subTest(row=row[0][:60]):
                    self.assertRegex(" | ".join(row), PERMALINK)

    def test_a_verified_row_names_what_it_checked_and_what_remains(self) -> None:
        """A status without evidence, or without the part that is not covered, is not a row."""
        for header, rows in self.status_tables:
            if "Sub-claim" not in header:
                continue
            evidence, remains = header.index("Evidence checked today"), header.index(
                "What remains unknown or unbuilt"
            )
            for row in rows:
                with self.subTest(row=row[0][:60]):
                    self.assertGreater(len(row[evidence]), 40)
                    self.assertTrue(row[remains].strip())

    def test_the_category_status_is_not_better_than_its_rows_allow(self) -> None:
        """A category is Verified only when every sub-claim in it is; it is not an average."""
        categories = [t for t in self.status_tables if "Reviewer" in t[0]][0][1]
        sub = [t for t in self.status_tables if "Sub-claim" in t[0]]
        for category, (_, rows) in zip(categories, sub, strict=True):
            statuses = {status_of(row[1]) for row in rows}
            with self.subTest(category=category[0][:40]):
                if status_of(category[4]) == "Verified":
                    self.assertEqual(statuses, {"Verified"})
                if statuses == {"Unassessed"}:
                    self.assertEqual(status_of(category[4]), "Unassessed")

    def test_there_is_no_overall_score_or_numeric_rating(self) -> None:
        """No total, no average, no n/10: a number needs its rationale and a maintainer review.

        A sentence that says there is none ("no overall score") is not a score.
        """
        flat = re.sub(r"\s+", " ", self.text)
        for match in SCORE.finditer(flat):
            before = flat[max(0, match.start() - 4) : match.start()].lower()
            self.assertTrue(before.endswith("no "), match.group(0))
        for line in self.text.splitlines():
            if line.startswith("|") and "Status" not in line:
                for cell in split(line):
                    self.assertNotRegex(cell, r"^\d+(\.\d+)?$", line[:80])

    def test_the_vocabulary_lists_exactly_the_four_statuses(self) -> None:
        """The definitions section names each one, in bold, once."""
        section = self.text.split("## Status vocabulary", 1)[1].split("\n## ", 1)[0]
        defined = set(re.findall(r"^- \*\*(\w+)\*\*", section, flags=re.MULTILINE))
        self.assertEqual(defined, STATUSES)

    def test_the_reassessment_queue_marks_rows_with_a_date_and_pull_requests(
        self,
    ) -> None:
        """Rows whose evidence changed are marked needs reassessment, and name why."""
        section = self.text.split("## Reassessment queue", 1)[1].split("\n## ", 1)[0]
        self.assertIn("needs reassessment", section)
        self.assertRegex(section, DATE)
        rows = [r for h, rs in tables(section) for r in rs]
        self.assertGreaterEqual(len(rows), 5)
        for row in rows:
            with self.subTest(row=row[0][:50]):
                self.assertRegex(row[1], r"/pull/\d+")

    def test_design_md_links_the_assessment(self) -> None:
        """A reader of the design document can find what the project claims and proves."""
        design = (ROOT / "docs" / "design.md").read_text(encoding="utf-8")
        self.assertIn("(assessment.md)", design)


class ComparisonTests(TestCase):
    """The comparison folder holds rules and a template, and no invented result."""

    def test_the_folder_has_its_readme_and_template(self) -> None:
        """Both files exist and the assessment links the readme."""
        self.assertTrue((COMPARISONS / "README.md").is_file())
        self.assertTrue((COMPARISONS / "TEMPLATE.md").is_file())
        self.assertIn(
            "assessment/comparisons/README.md", ASSESSMENT.read_text(encoding="utf-8")
        )

    def test_the_template_asks_for_every_pin_and_every_status(self) -> None:
        """Versions, the oracle, the commands and the status vocabulary are in the template."""
        template = (COMPARISONS / "TEMPLATE.md").read_text(encoding="utf-8")
        for field in (
            "Task sheet commit",
            "Kinforge",
            "Other tool",
            "Operating system and Python",
            "Check used for both sides",
            "Escaped errors",
            "not measured",
            "Reviewer",
            "Reviewed",
        ):
            self.assertIn(field, template)
        for status in STATUSES:
            self.assertIn(status, template)

    def test_the_readme_states_that_nothing_has_been_compared(self) -> None:
        """No record exists, and the index says so rather than showing a sample."""
        readme = re.sub(
            r"\s+", " ", (COMPARISONS / "README.md").read_text(encoding="utf-8")
        )
        self.assertIn("Nothing has been compared yet", readme)
        self.assertIn("no comparison has been run", readme)
        self.assertIn("not contain a second benchmark", readme)

    def test_any_record_in_the_folder_is_pinned_and_has_an_allowed_status(self) -> None:
        """When a record is added, it must name versions and a status from the vocabulary."""
        for record in COMPARISONS.glob("*/record.md"):
            text = record.read_text(encoding="utf-8")
            with self.subTest(record=record.parent.name):
                self.assertNotIn("<", re.sub(r"`[^`]*`", "", text).replace("<br>", ""))
                self.assertRegex(
                    text, r"(?m)^\| Status \| `?(%s)`? \|" % "|".join(STATUSES)
                )
                self.assertRegex(text, r"(?m)^\| Other tool \| .*\d")
