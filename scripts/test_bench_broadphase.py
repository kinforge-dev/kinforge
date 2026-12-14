"""Exercise the broad-phase benchmark on small grids with known pair counts."""

import contextlib
import io
import unittest

import bench_broadphase as bench


class BenchBroadphaseTests(unittest.TestCase):
    def test_sparse_grid_has_no_candidates_and_dense_grid_has_every_unconnected_pair(
        self,
    ) -> None:
        sparse, dense = (bench.measure(3, s, 0.0) for s in (2.0, 0.01))
        for row in (sparse, dense):
            self.assertEqual((row.carts, row.bodies, row.all_pairs), (9, 18, 153))
            self.assertEqual(row.connected, 9)  # each cart's base and payload
        self.assertEqual(sparse.candidates, 0)
        self.assertEqual(dense.candidates, 153 - 9)

    def test_the_documented_ten_by_ten_counts(self) -> None:
        sparse = bench.measure(10, 2.0, 0.0)
        dense = bench.measure(10, 0.01, 0.0)
        self.assertEqual((sparse.all_pairs, sparse.candidates), (19900, 0))
        self.assertEqual((dense.candidates, dense.connected), (19800, 100))

    def test_a_margin_admits_pairs_that_are_apart(self) -> None:
        # Carts 2 m apart have a gap well under 1.5 m between neighbours.
        gap = bench.measure(2, 2.0, 0.0)
        near = bench.measure(2, 2.0, 1.5)
        self.assertEqual(gap.candidates, 0)
        self.assertGreater(near.candidates, 0)

    def test_output_is_deterministic_and_labels_candidates(self) -> None:
        def run() -> str:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(
                    bench.main(["--grid", "2", "--spacing", "2", "0.01"]), 0
                )
            return out.getvalue()

        first = run()
        self.assertEqual(first, run())
        self.assertIn("2 x 2 warehouse carts", first)
        self.assertIn("contact is not implied", first)

    def test_bad_arguments_are_rejected(self) -> None:
        for args in (["--grid", "0"], ["--spacing", "0"], ["--margin", "-1"]):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    bench.main(args)
            self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
