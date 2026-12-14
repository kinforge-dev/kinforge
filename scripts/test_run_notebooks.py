"""Exercise the notebook runner's exit statuses without executing a kernel."""

import io
import os
from contextlib import redirect_stdout
from pathlib import Path
from unittest import TestCase, mock

import run_notebooks


class RunnerTests(TestCase):
    """Skipped passes, failed fails, nothing to run fails."""

    def main(self, results):
        """Run ``main`` with ``run`` returning the given results in order."""
        out = io.StringIO()
        with mock.patch.object(run_notebooks, "run", side_effect=results):
            with redirect_stdout(out):
                code = run_notebooks.main(["a.ipynb", "b.ipynb"][: len(results)])
        return code, out.getvalue()

    def test_passed_and_skipped_exit_zero(self) -> None:
        """A skipped notebook is named as skipped and does not fail the job."""
        code, text = self.main([("passed", ""), ("skipped", "no network")])
        self.assertEqual(code, 0)
        self.assertIn("skipped  b.ipynb", text)
        self.assertIn("no network", text)

    def test_any_failure_exits_one_and_shows_the_detail(self) -> None:
        """One failed notebook fails the run, and later ones still run."""
        code, text = self.main([("failed", "boom"), ("passed", "")])
        self.assertEqual(code, 1)
        self.assertIn("boom", text)
        self.assertIn("passed   b.ipynb", text)

    def test_no_notebooks_is_a_failure(self) -> None:
        """A missing folder must not look like success."""
        with mock.patch.object(run_notebooks, "NOTEBOOKS", Path("/nonexistent")):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(run_notebooks.main([]), 1)

    def test_an_offline_download_is_a_skip_unless_the_network_is_required(self) -> None:
        """The UR5e notebook skips on ``Ur5eUnavailable``; the variable makes it fail."""
        try:
            import nbformat
            from nbclient.exceptions import CellExecutionError
        except ImportError:
            self.skipTest("the notebooks extra is not installed")
        error = CellExecutionError("tb", "Ur5eUnavailable", "cannot download")
        with mock.patch("nbclient.NotebookClient.execute", side_effect=error):
            with mock.patch("nbformat.read", return_value=nbformat.v4.new_notebook()):
                self.assertEqual(run_notebooks.run(Path("x.ipynb"))[0], "skipped")
                with mock.patch.dict(os.environ, {"KINFORGE_REQUIRE_NETWORK": "1"}):
                    self.assertEqual(run_notebooks.run(Path("x.ipynb"))[0], "failed")
