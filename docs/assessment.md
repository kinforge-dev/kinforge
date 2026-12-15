# Kinforge project assessment

[Issue #66 (KF-060)](https://github.com/kinforge-dev/kinforge/issues/66) ·
[Roadmap #6](https://github.com/kinforge-dev/kinforge/issues/6) ·
[1.1.1 baseline](baseline-1.1.1.md) ·
[Adoption study protocol](adoption-study.md)

This document evaluates Kinforge across six independent project hypotheses at
commit [`1777e11800b9df47596e43f8ccf8863fe0973f0f`](https://github.com/kinforge-dev/kinforge/commit/1777e11800b9df47596e43f8ccf8863fe0973f0f)
(reviewed `2026-12-13`). It separates published goals from measured outcomes
and reports no aggregate numeric score and no per-category numeric rating.

## Status vocabulary

Every row has exactly one of four statuses. The strict wording follows the evidence
vocabulary of [baseline-1.1.1.md](baseline-1.1.1.md), renamed so that the status says
what the evidence does to the claim:

- **Verified** covers only the specific behavior that was checked, by a command or a
  test that can be re-run, at the commit and date in the row.
- **Contradicted** means a reproduced defect or an observation that refutes the claim
  (the baseline called this *Broken*).
- **Partial** means some of the claim was checked and some of it is absent or unproven:
  the cited evidence supports part of the claim, and the row says which part.
- **Unassessed** means the acceptance check has not been run or measured yet, or the
  artifact that would settle the claim does not exist (the baseline called this
  *Unknown*; a baseline *Missing* row is *Partial* when something was checked and
  *Unassessed* when nothing could be).

A category's status is **not** a sum or an average of its rows. There is **no overall
score and no per-row number**; a number would need its rationale and a maintainer review
linked from the row, and none exists. A row names a reviewer: until a maintainer has
reviewed it, it says so.

## Category summary

Each category states the observable claim it tests, the artifact that would settle it,
the counterexample that would refute it, its status, who reviewed it and when, and what
reopens it. The rows of the tables below record what is `Verified`, `Contradicted`,
`Partial` or `Unassessed` inside the repository today. Evidence that landed after
`2026-12-13` is listed in the [reassessment queue](#reassessment-queue), not silently
folded into a status.

| Category | Observable claim | Required artifact | Counterexample (would refute it) | Status | Reviewer | Reviewed | Reassessment trigger |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [Problem relevance](#1-problem-relevance) | Recurring defects in hand-authored URDF/SDF/Xacro workcells are reproduced and caught deterministically on real tasks. | Timed paired baseline tasks ([#30](https://github.com/kinforge-dev/kinforge/issues/30)) and practitioner error logs from [adoption-study.md](adoption-study.md) ([#65](https://github.com/kinforge-dev/kinforge/issues/65)). | A paired task set in which the hand-written baseline has no more escaped errors than the Kinforge workflow. | **Unassessed** | maintainer review pending | 2026-12-13 | Publication of [#30](https://github.com/kinforge-dev/kinforge/issues/30) paired error rates or first [#65](https://github.com/kinforge-dev/kinforge/issues/65) study cohort. |
| [Concept uniqueness](#2-concept-uniqueness) | Compiling versioned JSON templates, instance placements, state sidecars, and typed diffs yields a workflow advantage over native SDF, URDF, and Xacro. | Pinned like-for-like task suite against `libsdformat` SDF, URDF, and `xacro` ([#30](https://github.com/kinforge-dev/kinforge/issues/30), [#57](https://github.com/kinforge-dev/kinforge/issues/57)), kept under [comparisons](assessment/comparisons/README.md). | A fair comparison in which `xacro` macros or SDF `<include>` do the same revision tasks with the same effort and the same escaped errors. | **Unassessed** | maintainer review pending | 2026-12-13 | Pinned comparison artifacts in [#30](https://github.com/kinforge-dev/kinforge/issues/30) or [#57](https://github.com/kinforge-dev/kinforge/issues/57). |
| [Architecture](#3-architecture) | A target-independent `CompiledModel` IR cleanly serves multiple exporters and non-exporter consumers under shared invariants. | Multiple internal IR consumers, target capability preflight ([#28](https://github.com/kinforge-dev/kinforge/issues/28), [#36](https://github.com/kinforge-dev/kinforge/issues/36)), and an external consumer or public API contract ([#37](https://github.com/kinforge-dev/kinforge/issues/37), [#58](https://github.com/kinforge-dev/kinforge/issues/58)). | A target that needs the exporter to bypass the IR, or an exporter output that contradicts the IR (the multi-root URDF in [tests/fixtures/README.md](../tests/fixtures/README.md) was one). | **Partial** | maintainer review pending | 2026-12-13 | Fix for multi-root URDF ([#36](https://github.com/kinforge-dev/kinforge/issues/36)), API freeze ([#58](https://github.com/kinforge-dev/kinforge/issues/58)), or external consumer check ([#37](https://github.com/kinforge-dev/kinforge/issues/37)). |
| [Implementation maturity](#4-implementation-maturity) | Offline CI gates, reproducible archives, atomic writes, numerical tests, and external simulator/parser conformance verify release readiness. | Required CI gate ([ci.yml](../.github/workflows/ci.yml)), clean archive checks ([check-distributions.sh](../scripts/check-distributions.sh)), external ROS/Gazebo/`libsdformat` conformance ([#38](https://github.com/kinforge-dev/kinforge/issues/38)), and release dry-run report ([#63](https://github.com/kinforge-dev/kinforge/issues/63)). | A published goal that a consumer rejects: the README lists SDF for Gazebo and URDF for ROS, which CI did not check at the review date. | **Partial** | maintainer review pending | 2026-12-13 | Any red job in `Required checks`, failed [#38](https://github.com/kinforge-dev/kinforge/issues/38) conformance run, or red row in [#63](https://github.com/kinforge-dev/kinforge/issues/63). |
| [Open-source adoption](#5-open-source-adoption) | Independent external users complete repeat revisions on their own workcells and submit issues or pull requests. | Verified second-revision artifacts under [adoption-study.md](adoption-study.md) ([#65](https://github.com/kinforge-dev/kinforge/issues/65)), clean public quickstart ([#54](https://github.com/kinforge-dev/kinforge/issues/54)), and non-maintainer PR/issue records. | Independent users who start and do not return for a second revision, or a repository with stars and no external contribution. | **Unassessed** | maintainer review pending | 2026-12-13 | First completed [#65](https://github.com/kinforge-dev/kinforge/issues/65) follow-up window or external contributor submissions. |
| [Differentiation](#6-differentiation) | Practitioners achieve higher completion, fewer escaped errors, or faster diagnosis with Kinforge than with manual XML or macro workflows on paired tasks. | Controlled phase timings and error counts across workflows on the pinned dual-arm fixtures ([#30](https://github.com/kinforge-dev/kinforge/issues/30), [#57](https://github.com/kinforge-dev/kinforge/issues/57), [#65](https://github.com/kinforge-dev/kinforge/issues/65)). | Paired tasks on which the manual workflow is as fast and as correct once onboarding time is counted. | **Unassessed** | maintainer review pending | 2026-12-13 | First paired benchmark ([#30](https://github.com/kinforge-dev/kinforge/issues/30)) or external cohort summary ([#65](https://github.com/kinforge-dev/kinforge/issues/65)). |

Paired comparison material (native SDF, Xacro, and other tools) lives in
[assessment/comparisons/](assessment/comparisons/README.md), with every tool version
pinned. It holds templates only until the task sheets of
[#30](https://github.com/kinforge-dev/kinforge/issues/30) exist; no comparison has been run.

---

## 1. Problem relevance

**Claim under test:** Hand-authored URDF/SDF/Xacro robot and workcell files
suffer from recurring structural, reference, namespace, and state errors that
Kinforge reproduces and catches with source-pointer diagnostics.

- **Evidence required:** Paired task measurements ([#30](https://github.com/kinforge-dev/kinforge/issues/30))
  and practitioner study logs ([adoption-study.md](adoption-study.md),
  [#65](https://github.com/kinforge-dev/kinforge/issues/65)) showing recurring
  faults on real authoring and revision tasks. General qualitative complaints
  about XML verbosity are insufficient.

| Sub-claim | Status | Reviewed | Evidence checked today | What remains unknown or unbuilt |
| --- | --- | --- | --- | --- | --- |
| Baseline defects reproduced and guarded by automated regression tests | **Verified** | 2026-12-13 | [baseline-1.1.1.md](baseline-1.1.1.md) and [baseline-commands.md](baseline-commands.md) ([PR #71](https://github.com/kinforge-dev/kinforge/pull/71)) documented silent instance overwrites, rootless cycles, out-of-range joint states, and cross-instance SDF link leakage. These are now caught with stable `KF` codes and RFC 6901 pointers ([diagnostics.md](diagnostics.md), [PR #78](https://github.com/kinforge-dev/kinforge/pull/78)) and verified by `python -m pytest` across [test_compiled.py](../tests/test_compiled.py) ([PR #85](https://github.com/kinforge-dev/kinforge/pull/85)), [test_numeric.py](../tests/test_numeric.py) ([PR #86](https://github.com/kinforge-dev/kinforge/pull/86)), and [test_ownership.py](../tests/test_ownership.py) ([PR #88](https://github.com/kinforge-dev/kinforge/pull/88)). | Does not measure how often external practitioners encounter these faults without Kinforge. |
| Pinned fault-diagnosis fixture emits an exact pointer and non-zero CLI status | **Verified** | 2026-12-13 | Running `python -m kinforge.cli validate tests/fixtures/dual_arm_broken.json --format json` exits `1` and reports `KF201` at `/model/frames/1/attached_to` for unknown body `'missing_base'`, checked in [test_workcell.py](../tests/test_workcell.py) ([PR #91](https://github.com/kinforge-dev/kinforge/pull/91)). | Diagnosis speed and accuracy for external users remain unmeasured until [#65](https://github.com/kinforge-dev/kinforge/issues/65) runs. |
| Paired baseline error catalog across native SDF, URDF, and Xacro | **Unassessed** | 2026-12-13 | No versioned native-XML or Xacro baseline task sheets exist in the repository ([#30](https://github.com/kinforge-dev/kinforge/issues/30) open). | Baseline error frequency in native tools on equivalent tasks is unrecorded. |
| External practitioner problem frequency on non-maintainer workcells | **Unassessed** | 2026-12-13 | [adoption-study.md](adoption-study.md) ([PR #115](https://github.com/kinforge-dev/kinforge/pull/115)) defines the protocol; zero external sessions have been run ([#65](https://github.com/kinforge-dev/kinforge/issues/65) is open). | Whether setup and migration effort outweigh the prevented XML defects in external projects. |

---

## 2. Concept uniqueness

**Claim under test:** Separating authored robot/world structure and initial
joint state into versioned JSON templates, explicit placements, sidecar state
files, and typed semantic diffs provides a workflow capability distinct from a
new file syntax alone.

- **Evidence required:** Reproducible paired comparisons ([#30](https://github.com/kinforge-dev/kinforge/issues/30),
  [#57](https://github.com/kinforge-dev/kinforge/issues/57)) against pinned
  `xacro` and `libsdformat` `<include>` workflows on identical multi-instance
  and revision tasks. Having a custom JSON syntax is insufficient.

| Sub-claim | Status | Reviewed | Evidence checked today | What remains unknown or unbuilt |
| --- | --- | --- | --- | --- |
| One authored v1 spec compiles deterministically to SDF, URDF, and per-instance joint-state sidecars | **Verified** | 2026-12-13 | `kinforge build` ([cli.py](../kinforge/cli.py), [PR #93](https://github.com/kinforge-dev/kinforge/pull/93)) lowers [industrial_arm.json](../examples/industrial_arm.json) and [dual_arm.json](../examples/dual_arm.json) to SDF ([sdf.py](../kinforge/exporters/sdf.py)), URDF ([urdf.py](../kinforge/exporters/urdf.py)), and `<stem>.<instance>.joint_states.json` ([artifacts.py](../kinforge/exporters/artifacts.py), [PR #92](https://github.com/kinforge-dev/kinforge/pull/92)), checked in [test_golden_sdf.py](../tests/test_golden_sdf.py) ([PR #72](https://github.com/kinforge-dev/kinforge/pull/72)) and [test_artifacts.py](../tests/test_artifacts.py). | Determinism is verified, physical correctness is not: SDF link placement under SDF 1.8 pose semantics is wrong until [#97](https://github.com/kinforge-dev/kinforge/pull/97) ([#33](https://github.com/kinforge-dev/kinforge/issues/33)) merges, and no SDF or URDF parser has loaded the output. Behavior on downstream controllers consuming the sidecar format in ROS/Gazebo is untested. |
| Typed, unit-aware semantic diff with authored JSON pointers | **Verified** | 2026-12-13 | [diff.py](../kinforge/review/diff.py) ([PR #95](https://github.com/kinforge-dev/kinforge/pull/95)) emits `kinforge.diff/1` records keyed by `(kind, name)` with SI units (`m`, `rad`, `kg`) and `base_pointer`/`head_pointer`, verified by `python -m pytest tests/test_diff.py` ([test_diff.py](../tests/test_diff.py)). | Kinematic impact mapping (`impact.py`, [#26](https://github.com/kinforge-dev/kinforge/issues/26)) and CLI diff reporting ([#27](https://github.com/kinforge-dev/kinforge/issues/27)) are not on `master` yet; see [review-package.md](review-package.md). |
| Native URDF/SDF import and pinned Xacro/SDF comparison suite | **Unassessed** | 2026-12-13 | [loader.py](../kinforge/parser/loader.py) accepts JSON `0.1` and `1.0` only ([#55](https://github.com/kinforge-dev/kinforge/issues/55)–[#57](https://github.com/kinforge-dev/kinforge/issues/57) open), and no Xacro comparison tasks exist ([#30](https://github.com/kinforge-dev/kinforge/issues/30) open). | Fair side-by-side workflow comparison against Xacro macros and SDF `<include>` composition is **Unassessed**. |

---

## 3. Architecture

**Claim under test:** A canonical `CompiledModel` intermediate representation
decouples parsing and validation from downstream targets so multiple consumers
share one graph, ownership map, and transform model.

- **Evidence required:** Multiple independent consumers reading `CompiledModel`
  under enforced type and layering rules (`python -m mypy`, unit tests),
  complete target-capability preflight before export ([#28](https://github.com/kinforge-dev/kinforge/issues/28),
  [#36](https://github.com/kinforge-dev/kinforge/issues/36)), and at least one
  external consumer or stabilized public Python API ([#37](https://github.com/kinforge-dev/kinforge/issues/37),
  [#58](https://github.com/kinforge-dev/kinforge/issues/58)). A package
  directory layout alone is insufficient.

| Sub-claim | Status | Reviewed | Evidence checked today | What remains unknown or unbuilt |
| --- | --- | --- | --- | --- |
| Four internal consumers share `CompiledModel` and `O(V + E)` graph validation without cross-exporter coupling | **Verified** | 2026-12-13 | `CompiledModel` ([compiled.py](../kinforge/compiler/compiled.py), [PR #87](https://github.com/kinforge-dev/kinforge/pull/87), [PR #88](https://github.com/kinforge-dev/kinforge/pull/88)) and `KinematicGraph` ([graph.py](../kinforge/model/graph.py), [PR #85](https://github.com/kinforge-dev/kinforge/pull/85)) are consumed by [sdf.py](../kinforge/exporters/sdf.py), [urdf.py](../kinforge/exporters/urdf.py), [kinematics.py](../kinforge/compiler/kinematics.py) ([PR #89](https://github.com/kinforge-dev/kinforge/pull/89), [PR #90](https://github.com/kinforge-dev/kinforge/pull/90)), and [query.py](../kinforge/review/query.py) ([PR #94](https://github.com/kinforge-dev/kinforge/pull/94)) / [diff.py](../kinforge/review/diff.py) ([PR #95](https://github.com/kinforge-dev/kinforge/pull/95)). Strict typing across 29 files passes `python -m mypy` ([pyproject.toml](../pyproject.toml)). | All four consumers live in this repository; none is an external third-party consumer. |
| Target preflight rejects multi-root worlds when exporting to single-robot URDF | **Contradicted** | 2026-12-13 | Exporting multi-instance documents ([two_arms.json](../tests/fixtures/two_arms.json), [dual_arm.json](../examples/dual_arm.json)) through [urdf.py](../kinforge/exporters/urdf.py) writes multiple root links inside one `<robot>` element, documented as a known counterexample in [tests/fixtures/README.md](../tests/fixtures/README.md) ([#28](https://github.com/kinforge-dev/kinforge/issues/28), [#36](https://github.com/kinforge-dev/kinforge/issues/36) open). | Single-tree URDF preflight or per-instance URDF splitting is not yet implemented. |
| Primitive inertia tensors wired through IR to SDF and URDF exports | **Partial** | 2026-12-13 | Analytic box, cylinder, and sphere inertia tensors exist in [inertia.py](../kinforge/model/inertia.py) and [test_inertia.py](../tests/test_inertia.py) ([PR #98](https://github.com/kinforge-dev/kinforge/pull/98)), but [sdf.py](../kinforge/exporters/sdf.py) and [urdf.py](../kinforge/exporters/urdf.py) currently emit `<mass>` only ([#31](https://github.com/kinforge-dev/kinforge/issues/31), [#32](https://github.com/kinforge-dev/kinforge/issues/32)). | Full `<inertial>` tensor emission and simulator physics validation remain unbuilt. |
| Public Python API contract and independent external consumer | **Unassessed** | 2026-12-13 | Internal callers import `kinforge.parser`, `kinforge.compiler`, and `kinforge.review` directly; [kinforge/__init__.py](../kinforge/__init__.py) is empty ([#58](https://github.com/kinforge-dev/kinforge/issues/58) open). | Whether external tools can integrate without coupling to internal module paths. |

---

## 4. Implementation maturity

**Claim under test:** Automated CI gates, isolated package checks, atomic output
staging, and independent numerical and simulator checks establish reliable
day-to-day operation and release readiness.

- **Evidence required:** Enforced multi-interpreter CI job (`Required checks` in
  [ci.yml](../.github/workflows/ci.yml)), clean wheel/sdist installation outside
  the source tree ([check-distributions.sh](../scripts/check-distributions.sh)),
  deterministic hash-seed-invariant builds ([build-outputs.md](build-outputs.md)),
  known-answer numerical tests, AND external parser/simulator conformance jobs
  (`libsdformat`, ROS `check_urdf` / `robot_state_publisher`, Gazebo;
  [#38](https://github.com/kinforge-dev/kinforge/issues/38)) plus release
  readiness reporting ([#63](https://github.com/kinforge-dev/kinforge/issues/63)).
  Statement coverage alone is insufficient.

| Sub-claim | Status | Reviewed | Evidence checked today | What remains unknown or unbuilt |
| --- | --- | --- | --- | --- |
| Multi-version test, coverage, lint, typing, security, and archive gates | **Verified** | 2026-12-13 | [ci.yml](../.github/workflows/ci.yml) ([PR #74](https://github.com/kinforge-dev/kinforge/pull/74)) gates merges via `Required checks` across `test` (CPython 3.10–3.15, golden diff guard, [check_coverage.py](../scripts/check_coverage.py) `>=94%` statement / `>=82%` branch floors), `quality` (`pre-commit`, `python -m mypy`, `unittest discover -s scripts`), `package` ([check-distributions.sh](../scripts/check-distributions.sh), [PR #73](https://github.com/kinforge-dev/kinforge/pull/73)), and `security` (`bandit`, [audit-dependencies.sh](../scripts/audit-dependencies.sh)). Locally verified: `464 passed` in `pytest` and `29` files clean in `mypy`. | Hosted ruleset activation on GitHub requires admin import of [default-branch.json](../.github/rulesets/default-branch.json) (see [.github/workflows/README.md](../.github/workflows/README.md)). |
| Release tag workflow verifies clean wheel and sdist installs before publishing | **Verified** | 2026-12-13 | [release.yml](../.github/workflows/release.yml) ([PR #99](https://github.com/kinforge-dev/kinforge/pull/99)) checks `pyproject.toml` tag parity, runs `twine check --strict`, and installs both wheel and sdist in isolated virtual environments outside the checkout before PyPI upload. | Live tag dry-run evidence and release readiness scorecard ([#63](https://github.com/kinforge-dev/kinforge/issues/63), [#64](https://github.com/kinforge-dev/kinforge/issues/64)) have not been executed yet. |
| Deterministic serialization, atomic staging, rollback, and known-answer kinematics | **Verified** | 2026-12-13 | [artifacts.py](../kinforge/exporters/artifacts.py) and [test_artifacts.py](../tests/test_artifacts.py) ([PR #92](https://github.com/kinforge-dev/kinforge/pull/92)) verify well-formed XML staging and rollback; [test_workcell.py](../tests/test_workcell.py) ([PR #91](https://github.com/kinforge-dev/kinforge/pull/91)), [test_kinematics.py](../tests/test_kinematics.py) ([PR #90](https://github.com/kinforge-dev/kinforge/pull/90)), and [test_schema_compatibility.py](../tests/test_schema_compatibility.py) check closed-form poses and offline JSON Schema parity. | A first scaling harness and the linear membership fix are merged ([PR #102](https://github.com/kinforge-dev/kinforge/pull/102), [#60](https://github.com/kinforge-dev/kinforge/issues/60)); resource budgets for large worlds and loader input limits ([#61](https://github.com/kinforge-dev/kinforge/issues/61)) are still open. |
| External ROS, `libsdformat`, and Gazebo conformance checks | **Unassessed** | 2026-12-13 | [README.md](../README.md) lists `"SDF exporter (Gazebo)"` and `"URDF exporter (ROS-compatible)"` under Features, whereas [.github/workflows/README.md](../.github/workflows/README.md) explicitly notes that CI performs offline compilation checks only ([#33](https://github.com/kinforge-dev/kinforge/issues/33), [#35](https://github.com/kinforge-dev/kinforge/issues/35), [#37](https://github.com/kinforge-dev/kinforge/issues/37), [#38](https://github.com/kinforge-dev/kinforge/issues/38) open). | Actual parser acceptance and kinematic parity inside Gazebo and ROS 2 remain **Unassessed** (untested goals, not verified compatibility). |

---

## 5. Open-source adoption

**Claim under test:** Practitioners outside the maintainer team install
Kinforge, complete a second revision on their own workcells, and participate
through issues or pull requests.

- **Evidence required:** Anonymized session and 30-day follow-up artifacts collected
  under [adoption-study.md](adoption-study.md) ([#65](https://github.com/kinforge-dev/kinforge/issues/65)),
  verified clean-room public quickstart runs ([#54](https://github.com/kinforge-dev/kinforge/issues/54)),
  and external contributor activity. GitHub stars or survey intent alone are
  insufficient.

| Sub-claim | Status | Reviewed | Evidence checked today | What remains unknown or unbuilt |
| --- | --- | --- | --- | --- |
| Working quick-start example, CLI subcommands, and contributor guide | **Verified** | 2026-12-13 | [README.md](../README.md) quick-start command `kinforge build examples/industrial_arm.json --out arm.sdf` targets a tracked file (replacing the missing `examples/kuka_like_arm_v1.json` reported as broken in [baseline-1.1.1.md](baseline-1.1.1.md)), `kinforge validate` and `kinforge completion` work with documented exit codes ([cli.py](../kinforge/cli.py), [test_cli.py](../tests/test_cli.py), [PR #93](https://github.com/kinforge-dev/kinforge/pull/93)), and contributor checks are documented in [CONTRIBUTING.md](../CONTRIBUTING.md). | End-to-end public quickstart verification from a published PyPI release post-1.1.1 ([#54](https://github.com/kinforge-dev/kinforge/issues/54)) has not been published yet. |
| Repeatable external adoption study protocol and decision template | **Verified** | 2026-12-13 | Defined in [adoption-study.md](adoption-study.md) ([PR #115](https://github.com/kinforge-dev/kinforge/pull/115)) with explicit operational definitions for independent users, artifact-backed repeat use, three-state follow-up tracking, and pre-registered investment thresholds. | Protocol existence is not adoption evidence; no sessions have been run. |
| Executed external study dataset and independent repeat-use count | **Unassessed** | 2026-12-13 | No study CSV or completed decision record exists ([#65](https://github.com/kinforge-dev/kinforge/issues/65) open). | External onboarding pass rate, repeat-use rate on independent workcells, and external contributor retention are **Unassessed**. |

---

## 6. Differentiation

**Claim under test:** On like-for-like workcell authoring, placement-revision,
and fault-diagnosis tasks, users reach correct outputs faster or with fewer
escaped errors in Kinforge than in hand-edited SDF/URDF or Xacro.

- **Evidence required:** Controlled within-subject or counterbalanced task runs
  ([#30](https://github.com/kinforge-dev/kinforge/issues/30),
  [#57](https://github.com/kinforge-dev/kinforge/issues/57),
  [#65](https://github.com/kinforge-dev/kinforge/issues/65)) reporting
  completion rate, escaped error rate, and median onboarding, execution, and
  diagnosis times per workflow. Feature checklists alone are insufficient.

| Sub-claim | Status | Reviewed | Evidence checked today | What remains unknown or unbuilt |
| --- | --- | --- | --- | --- |
| Pinned three-stage dual-arm benchmark tasks with closed-form ground truth | **Verified** | 2026-12-13 | [examples/dual_arm.json](../examples/dual_arm.json), [tests/fixtures/dual_arm_moved.json](../tests/fixtures/dual_arm_moved.json), and [tests/fixtures/dual_arm_broken.json](../tests/fixtures/dual_arm_broken.json) are documented with analytic world and relative coordinates in [examples/README.md](../examples/README.md) and verified at zero and default joint states in [test_workcell.py](../tests/test_workcell.py) ([PR #91](https://github.com/kinforge-dev/kinforge/pull/91)). | Equivalent native SDF, URDF, and Xacro task baselines ([#30](https://github.com/kinforge-dev/kinforge/issues/30), [#57](https://github.com/kinforge-dev/kinforge/issues/57)) are not yet committed. |
| CLI review workflow for diff and kinematic impact inspection | **Partial** | 2026-12-13 | Library modules [query.py](../kinforge/review/query.py) ([PR #94](https://github.com/kinforge-dev/kinforge/pull/94)) and [diff.py](../kinforge/review/diff.py) ([PR #95](https://github.com/kinforge-dev/kinforge/pull/95)) exist, but `impact.py` ([#26](https://github.com/kinforge-dev/kinforge/issues/26)), `report.py`, and CLI subcommands ([#27](https://github.com/kinforge-dev/kinforge/issues/27)) are not yet merged. | Practitioners cannot yet invoke `kinforge diff` or `kinforge inspect` from the CLI during study tasks. |
| Measured speed, completion, and error-rate delta versus native XML/Xacro | **Unassessed** | 2026-12-13 | No internal baseline run ([#30](https://github.com/kinforge-dev/kinforge/issues/30)) or external practitioner cohort ([#65](https://github.com/kinforge-dev/kinforge/issues/65)) has been conducted. | Whether Kinforge reduces total revision + diagnosis time and escaped coordinate errors once onboarding time is included. |

---

## Reassessment queue

The statuses above are as of `2026-12-13`. Work merged since then touches the evidence
of the rows below, so each is marked **needs reassessment** (marked `2026-12-14`). The
status in the row is not changed until the row is re-checked with the audit rule in the
procedure below; this list is not a new assessment.

| Row | Merged since the review (pull request) | What to re-check |
| --- | --- | --- |
| Architecture: target preflight rejects multi-root worlds for single-robot URDF | [#105](https://github.com/kinforge-dev/kinforge/pull/105) | One connected URDF tree per instance, with reported conversion losses: re-run the multi-instance exports. |
| Uniqueness: one authored spec compiles to SDF, URDF and sidecars | [#97](https://github.com/kinforge-dev/kinforge/pull/97) | SDF link placement with explicit `relative_to` frames. |
| Architecture: primitive inertia tensors through the IR to SDF and URDF | [#138](https://github.com/kinforge-dev/kinforge/pull/138), [#173](https://github.com/kinforge-dev/kinforge/pull/173) | Inertial export and tensors derived from a primitive: the "missing" part may now exist. |
| Architecture: public Python API contract | [#175](https://github.com/kinforge-dev/kinforge/pull/175), [#181](https://github.com/kinforge-dev/kinforge/pull/181) | `kinforge.load`, `loads`, `build`, `BuildResult`, limits and their stability promise in [python-api.md](python-api.md). |
| Maturity: external ROS, `libsdformat` and Gazebo conformance | [#169](https://github.com/kinforge-dev/kinforge/pull/169), [#170](https://github.com/kinforge-dev/kinforge/pull/170) | A Gazebo smoke job and a [conformance report](conformance.md) now exist, for one case on SDF and three on URDF. |
| Differentiation: CLI review workflow for diff and impact | [#101](https://github.com/kinforge-dev/kinforge/pull/101), [#113](https://github.com/kinforge-dev/kinforge/pull/113), [#152](https://github.com/kinforge-dev/kinforge/pull/152), [#153](https://github.com/kinforge-dev/kinforge/pull/153) | `kinforge inspect` and `kinforge diff` (and for URDF files) exist; the review workflow is scripted in [#159](https://github.com/kinforge-dev/kinforge/pull/159). |
| Uniqueness: native URDF import and comparison suite | [#111](https://github.com/kinforge-dev/kinforge/pull/111), [#152](https://github.com/kinforge-dev/kinforge/pull/152), [#153](https://github.com/kinforge-dev/kinforge/pull/153) | A URDF reader and URDF diff exist; the Xacro and SDF comparison tasks of [#30](https://github.com/kinforge-dev/kinforge/issues/30) still do not. |
| Adoption: working quick start | [#159](https://github.com/kinforge-dev/kinforge/pull/159), [#162](https://github.com/kinforge-dev/kinforge/pull/162) | A tested quick start and `kinforge example`; a published-release run ([#54](https://github.com/kinforge-dev/kinforge/issues/54)) is still outstanding. |

## Reassessment procedure

1. **Trigger:** Re-open this document whenever any reassessment trigger in the
   summary table fires—specifically on a failing required check in
   [ci.yml](../.github/workflows/ci.yml), a failed external conformance test
   ([#38](https://github.com/kinforge-dev/kinforge/issues/38)), a red row in
   the release report ([#63](https://github.com/kinforge-dev/kinforge/issues/63)),
   or a newly completed comparison/study record
   ([#30](https://github.com/kinforge-dev/kinforge/issues/30),
   [#57](https://github.com/kinforge-dev/kinforge/issues/57),
   [#65](https://github.com/kinforge-dev/kinforge/issues/65)).
2. **Audit rule:** Record the new commit SHA and ISO review date (`YYYY-MM-DD`),
   verify every `Verified` claim directly by running the cited command or test,
   check every cited PR with `gh pr view`, and leave unmeasured outcomes as
   `Unassessed` without numeric scores.
