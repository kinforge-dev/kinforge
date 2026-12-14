# Workcell benchmark: status and results

**No real participant has run this benchmark.** [`results.csv`](results.csv) is the
sheet for real trials and it is empty (a header only). Nothing here is a finding about
Kinforge, and no number below may be quoted as one.

What exists:

| Piece | Where | State |
| --- | --- | --- |
| Equivalent fixtures (Kinforge JSON, SDFormat 1.8, Xacro) | [`README.md`](README.md), `native/`, `xacro/` | Done; poses checked to 1e-9 m by `tests/test_benchmark_fixtures.py` |
| Protocol: tasks, counterbalancing, scoring, decision rule | [`PROTOCOL.md`](PROTOCOL.md) | Done |
| Real results sheet | [`results.csv`](results.csv) | Empty; the protocol's 8 columns |
| Analysis | [`scripts/analyze_benchmark.py`](../../scripts/analyze_benchmark.py) | Done; tested by `scripts/test_analyze_benchmark.py` |
| Reference answers | `REFERENCE` in the script | Recomputed from `examples/dual_arm.json` by `tests/test_benchmark_reference.py` |
| Harness self-test data | [`synthetic.csv`](synthetic.csv) | Every row is `synthetic=true`; made up |

## Recording and analysing trials

Copy [`results.csv`](results.csv)'s header into the working file, add one row per
`(participant, tool, task)` as [`PROTOCOL.md`](PROTOCOL.md) defines, then run:

```bash
python scripts/analyze_benchmark.py benchmarks/workcell/results.csv          # text
python scripts/analyze_benchmark.py benchmarks/workcell/results.csv --json   # data
```

The optional `reported` column holds the participant's answers as a JSON object
(for example `{"right/marker@world": [2, 0.4, 0]}`; the keys are the `REFERENCE` entries
of the script). When it is present the answers are re-scored against the reference table
with the protocol's tolerance of 1e-6 m and rad, a run counts as a success only if it is
recorded as one **and** its answers match, and every disagreement is listed. Which task
variant applies follows from the tool and `order`: the first workflow of the session
(the baseline in `AB`, Kinforge in `BA`) is pass 1, the second is pass 2.

The script never turns a missing, failed or untimed run into a zero: such a pair is
`incomplete` and stays out of every statistic, and the median percentage reduction uses
only complete pairs with a positive baseline time. Synthetic rows print a
`SYNTHETIC DATA, NOT USER RESULTS` banner, cannot be mixed with real rows, and must use
`SYN` participant IDs (only they may), so a row that loses its `synthetic` column is
refused instead of read as a trial. A success with no `reported` answers cannot be
re-scored: it is counted but listed as unverified. Prefer to record `reported` for every
run.

## Synthetic dry run (not data)

[`synthetic.csv`](synthetic.csv) has 63 invented rows for 8 participants whose IDs are `SYN01` to `SYN08` (real IDs are `P01`, `P02`, ...), with an
abandoned baseline run, a baseline pose mismatch, a missing Kinforge run, a pair of
identical timings, and one run recorded as a success whose reported answer is wrong. It
exists only to show that the harness pairs, excludes and flags correctly. Its output:

```
*** SYNTHETIC DATA, NOT USER RESULTS ***

Participants: 8   runs: 63
Pairs: 32 total, 28 complete, 4 incomplete

Setup (median seconds per tool, over each tool's own participants; not paired):
  kinforge  n=8   median=337
  sdf       n=4   median=433.5
  xacro     n=4   median=406

Task seconds (median over successful runs):
  add_second_arm          kinforge=194.5 (8/8 ok)  sdf=198 (4/4 ok)  xacro=329 (3/4 ok)
  rotate_base             kinforge=241.5 (8/8 ok)  sdf=432 (3/4 ok)  xacro=306.5 (4/4 ok)
  locate_broken_endpoint  kinforge=260 (7/7 ok)  sdf=304.5 (4/4 ok)  xacro=274.5 (4/4 ok)
  report_relative_pose    kinforge=245 (7/8 ok)  sdf=328.5 (4/4 ok)  xacro=375.5 (4/4 ok)

Median paired difference (baseline - kinforge), complete pairs: 89 s
Median reduction in task time: 25.45%  (over 28 complete pair(s) with a positive baseline, from 8 participant(s))
Errors by kind (failed runs): abandoned=1, pose_mismatch=1, rescored_wrong_answer=1

Incomplete pairs (never counted as zero):
  SYN02 rotate_base: baseline run failed (pose_mismatch)
  SYN03 locate_broken_endpoint: kinforge run missing
  SYN05 report_relative_pose: kinforge run failed (rescored_wrong_answer)
  SYN06 add_second_arm: baseline run failed (abandoned)

Recorded success disagrees with the re-scored answers:
  line 40 SYN05 kinforge report_relative_pose: recorded True, re-scored False

*** SYNTHETIC DATA, NOT USER RESULTS ***
```

The percentage above comes from numbers drawn at random for this file. It says nothing
about Kinforge.

## What still needs real reviewers

Nothing below can be done by the maintainers alone or simulated.

1. **Recruit** participants outside the maintainer team, per the consent and data
   handling rules of [`docs/adoption-study.md`](../../docs/adoption-study.md). Nobody has
   been contacted.
2. **Fix the cohort baseline** (`sdf` for Gazebo users, `xacro` for ROS users) before
   recruiting, and decide the sample size; the protocol does not set one.
3. **Check the setup instructions** of [`README.md`](README.md) on the participants' own
   machines (`gz sdf`, `xacro`, `kinforge`): setup time is measured, so a broken install
   step is a result.
4. **Run the sessions**, AB and BA alternating from `P01`, with the timer rules of the
   protocol, and record every run, including failures and timeouts.
5. **Score and publish**: run the script on the real sheet, commit only the anonymised
   table, and report `n`, incomplete pairs and errors next to any percentage.
6. **Apply the decision rule**: if completed pairs show no meaningful reduction, or most
   participants would rather inspect existing SDF and URDF files, prioritise native
   loading, inspection, diff and lint (#55 to #57) over more JSON authoring features
   ([`PROTOCOL.md`](PROTOCOL.md#post-trial-debrief-and-roadmap-decision-rule)).
