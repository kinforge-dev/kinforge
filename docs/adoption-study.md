# External adoption study protocol

[Issue #65 (KF-059)](https://github.com/kinforge-dev/kinforge/issues/65) ·
[Roadmap #6](https://github.com/kinforge-dev/kinforge/issues/6) ·
[Project assessment](assessment.md) ·
[Dual-arm reference](../examples/README.md)

This document defines a repeatable protocol for evaluating external practitioner
adoption, workflow friction, and repeat use of Kinforge. **It is a protocol to
run, not a completed study report: no external participants have been enrolled
and no results exist yet.** Recruitment, consent collection, and publication
remain strictly with maintainers; nothing in Kinforge collects telemetry or
contacts users.

---

## 1. Prerequisites and workflow arms

Run this protocol only after the internal paired baseline ([#30](https://github.com/kinforge-dev/kinforge/issues/30))
establishes task sheets and pinned baseline tool versions, and after maintainers
authorize external recruitment.

Pin the exact Kinforge version (or commit SHA), Python version, operating
system, and baseline XML/macro tool versions before enrolling the first
participant of a cohort:

- **Manual / macro baseline (`manual`):** Hand-edited SDF/URDF or pinned
  `xacro` workflow from [benchmarks/workcell/PROTOCOL.md](../benchmarks/workcell/PROTOCOL.md) ([#30](https://github.com/kinforge-dev/kinforge/issues/30)).
- **Structured authoring (`kinforge_json`):** Authoring, revising, and
  validating Kinforge JSON (`0.1`, `1.0`, `1.1`) specifications with
  `kinforge build`, `kinforge validate`, `kinforge inspect`, and `kinforge diff`
  ([cli.py](../kinforge/cli.py)).
- **Native import (`native_import`, optional third arm):** Native pre-expanded
  URDF inspection and comparison (`kinforge inspect FILE.urdf`,
  `kinforge diff base.urdf head.urdf`; [urdf-import.md](urdf-import.md)) and
  placed-model SDF comparison (`kinforge diff base.sdf head.sdf`;
  [build-outputs.md](build-outputs.md#comparing-sdf-files)) are now available
  ([#55](https://github.com/kinforge-dev/kinforge/issues/55)–[#57](https://github.com/kinforge-dev/kinforge/issues/57);
  full SDF model import is out of scope). Include this arm as a third
  counterbalanced arm when evaluating in-place XML review.

Randomize and counterbalance workflow order across participants (`manual -> kinforge_json`
versus `kinforge_json -> manual`, or a balanced Latin square when three arms are
active) so learning-order effects can be analyzed separately from tool effects.

---

## 2. Participants and operational definitions

- **Target sample:** 10 to 15 external robotics or simulation practitioners with
  prior URDF, SDF, Xacro, ROS, or Gazebo experience.
- **Independent user:** A person outside the Kinforge maintainer and contributor
  team, running in their own environment (and, during follow-up, working on a
  non-maintainer robot or workcell).
- **Repeat use:** At least a **second distinct revision** made with Kinforge to
  the participant's own independent workcell after the guided session,
  confirmed by a concrete artifact (a git diff/commit hash, exported SDF/URDF
  SHA-256 digest pair, or saved `kinforge validate --format json` output).
  **Completing only the guided session or stating intent in a survey does not
  count as repeat use.**
- **Follow-up states:** Track 30-day follow-up status as three mutually
  exclusive values—`completed`, `not_completed`, or `unknown` (no response
  within the follow-up window). Never merge `unknown` into `completed` or drop
  non-responders from the denominator.

---

## 3. Study tasks

All guided session tasks reuse the repository's pinned dual-arm workcell
fixtures documented in [examples/README.md](../examples/README.md) and verified
by [tests/test_workcell.py](../tests/test_workcell.py) so ground-truth answers
cannot drift.

Time **onboarding**, **task execution**, and **fault diagnosis** separately.
Enforce a fixed per-phase time ceiling (for example, 15 minutes for onboarding,
20 minutes per task); record timeouts as censored (`completed = false` with the
ceiling duration), never as `0` seconds.

### Phase 0 — Onboarding (timed separately)

1. Starting from a clean Python 3.10+ virtual environment and only the published
   documentation ([README.md](../README.md)), install Kinforge and verify the
   CLI (`kinforge --help`).
2. Validate the unmodified baseline file:
   ```bash
   kinforge validate examples/dual_arm.json
   ```
3. Stop the onboarding timer once `kinforge validate` exits `0`. Record any
   environment or packaging friction before starting Task 1.

### Task 1 — Baseline workcell build and inspection

- **Fixture:** [examples/dual_arm.json](../examples/dual_arm.json) (v1.0
  two-instance asymmetric cell: `left_arm` in namespace `left` at `(0, 0, 0)` m,
  yaw `0`, default shoulder `+π/2`; `right` in namespace `right` at `(2, 0, 0)` m,
  yaw `+π/2`, default shoulder `−π/2`).
- **Action:** Build the workcell to SDF (`kinforge build examples/dual_arm.json --out cell.sdf`)
  and report the emitted model names, per-model link and joint counts, generated
  joint-state sidecars, and baseline world coordinates of `left/marker` and
  `right/marker`.
- **Objective pass criterion:** Exit status `0`; SDF world contains models
  `left_arm` and `right` with `4` links and `3` joints each (after frame
  lowering), sidecars for both placements, `left/marker` at `(0.4, 0, 0)` m, and
  `right/marker` at `(2, 0.4, 0)` m.

### Task 2 — Placement revision

- **Reference target:** [tests/fixtures/dual_arm_moved.json](../tests/fixtures/dual_arm_moved.json).
- **Action:** Starting from `dual_arm.json` (or the equivalent native baseline
  in the `manual` arm), shift the `right` arm base by `+0.25 m` along world `+X`
  without altering its `+π/2` yaw, local marker offset `(0.4, 0, 0)` m, or
  `left_arm` placement. Rebuild the cell and report the updated world position
  of `right/marker` and its translation relative to `left/marker`.
- **Objective pass criterion** (from [examples/README.md](../examples/README.md)
  and [tests/test_workcell.py](../tests/test_workcell.py)):
  - `right/base` in `world`: `(2.25, 0, 0)` m, yaw `π/2`
  - `right/marker` in `world`: `(2.25, 0.4, 0)` m
  - `right/marker` in `right/base`: `(0.4, 0, 0)` m
  - `right/marker` in `left/marker`: `(1.85, 0.4, 0)` m, relative yaw `π/2`

### Task 3 — Fault diagnosis and repair

- **Fixture:** [tests/fixtures/dual_arm_broken.json](../tests/fixtures/dual_arm_broken.json),
  where `marker` attaches to undeclared body `"missing_base"`.
- **Action:** Attempt to validate or build the broken file, identify the exact
  failing entity, JSON pointer, and diagnostic code, repair the fault so the
  marker attaches to `"base"`, and confirm a clean build with no leftover
  staging artifacts from the failed attempt.
- **Objective pass criterion:** Participant identifies `KF201` at
  `/model/frames/1/attached_to` (`diagnostics.md` catalog:
  [diagnostics.md](diagnostics.md)), repairs `attached_to` to `"base"`, and
  achieves exit status `0` (`[]` from `kinforge validate --format json`).

### Post-session 30-day follow-up — Independent repeat use

- **Action:** Thirty days after the guided session, ask consenting participants
  one structured check-in: whether they modeled or revised one of their own
  workcells with Kinforge and, if they made at least a **second revision**, to
  share an anonymized verification artifact (for example, diff summary or output
  hashes with proprietary mesh/project names redacted).
- **Recording:** Set `followup_status` to `completed`, `not_completed`, or
  `unknown`, and set `second_revision_artifact` to `verified` only when an
  artifact confirms a second change on an independent workcell.

---

## 4. Measures and data template

Record one row per `(participant_id, workflow)` using only standard CSV types
and no personally identifying fields:

| Column | Type / allowed values | Definition |
| --- | --- | --- |
| `participant_id` | `P01`..`P99` | Random or sequential anonymous study identifier. |
| `independent_user` | `true` \| `false` | `true` only for participants outside the maintainer team. |
| `workflow` | `manual` \| `kinforge_json` \| `native_import` | Evaluated workflow arm. |
| `workflow_order` | `1` \| `2` \| `3` | Position of this workflow in the participant's counterbalanced sequence. |
| `kinforge_version` | string | Exact version or 40-char git commit SHA tested. |
| `onboarding_s` | float | Elapsed seconds for Phase 0 (`NA` for `manual` if already installed, or baseline setup time). |
| `task1_build_s` | float | Elapsed seconds for Task 1 (set to ceiling if `task1_completed = false`). |
| `task1_completed` | `true` \| `false` | Whether Task 1 met all objective pass criteria before the time ceiling. |
| `task2_revision_s` | float | Elapsed seconds for Task 2. |
| `task2_completed` | `true` \| `false` | Whether Task 2 met all coordinate and export criteria. |
| `task3_diagnosis_s` | float | Elapsed seconds for Task 3. |
| `task3_completed` | `true` \| `false` | Whether Task 3 identified the fault and repaired the build cleanly. |
| `censored` | `true` \| `false` | `true` if any phase hit the time ceiling or was abandoned early. |
| `escaped_errors` | integer (`>= 0`) | Count of incorrect coordinates, wrong namespaces, or invalid XML files submitted by the participant as finished. |
| `validation_attempts` | integer (`>= 0`) | Number of `kinforge validate` / `kinforge build` (or baseline checker) runs executed. |
| `followup_status` | `completed` \| `not_completed` \| `unknown` | Status at the 30-day follow-up check. |
| `second_revision_artifact` | `verified` \| `none` | `verified` only when an artifact confirms a second independent workcell change. |
| `friction_tags` | semicolon-separated tags | Short anonymized categories (for example `install`, `schema_field`, `pose_rpy`, `missing_importer`). |

Blank CSV header template (copy to an untracked study work directory during data
collection; commit only reviewed, anonymized tables). The same header is
committed as [studies/adoption-results-template.csv](studies/adoption-results-template.csv),
which `scripts/adoption_summary.py` reads:

```csv
participant_id,independent_user,workflow,workflow_order,kinforge_version,onboarding_s,task1_build_s,task1_completed,task2_revision_s,task2_completed,task3_diagnosis_s,task3_completed,censored,escaped_errors,validation_attempts,followup_status,second_revision_artifact,friction_tags
```

---

## 5. Consent and data handling

Present and obtain explicit opt-in consent before starting Phase 0:

> **Consent template:** You are invited to an optional usability and workflow
> evaluation of Kinforge. During a ~45–60 minute session you will install the
> tool, build and modify a small two-arm workcell, and diagnose a broken
> fixture; 30 days later we will send one optional check-in asking whether you
> used Kinforge on a workcell of your own. We record task timings, command exit
> statuses, error counts, and anonymized friction notes under a participant code
> (`P01`, `P02`, ...). We do not collect telemetry, screen recordings, names,
> employer identifiers, or proprietary robot files. Participation is voluntary:
> you may stop at any time or request deletion of your coded row by quoting your
> participant ID before anonymized summary results are published.

Data-handling rules:

1. **No telemetry:** Never add network beacons, crash uploads, or usage pings to
   `kinforge`.
2. **Offline key separation:** If an email or handle is kept solely to send the
   single 30-day follow-up check-in, store the `participant_id -> contact` map
   offline outside git and delete it permanently once the 30-day window closes.
3. **Path and asset redaction:** Strip usernames, hostnames, absolute home
   directories, and proprietary link/mesh names before committing any anonymized
   CSV or friction log.

---

## 6. Analysis rules

[scripts/adoption_summary.py](../scripts/adoption_summary.py) (standard library only)
applies these rules to a results sheet: `python scripts/adoption_summary.py results.csv`
(`--format json` for a machine-readable summary). It refuses a sheet that does not match
the template and lists every bad row with its line. On the blank template it prints
`no evidence collected` and the next experiment. Its tests use invented rows and say so;
no study has been run.

1. **Empty dataset (`N = 0`, current state):** Report `"no evidence collected"`
   and name the next prerequisite experiment (currently [#30](https://github.com/kinforge-dev/kinforge/issues/30)).
   Never report `0%` error rates or `0` medians from an empty sheet.
2. **Speed never without accuracy:** For every workflow (`manual`,
   `kinforge_json`, and `native_import` when active), report task completion
   rate (`completed / enrolled`) and total/per-task `escaped_errors` alongside
   median and interquartile range (plus min–max when `N < 15`) of
   `onboarding_s`, `task1_build_s`, `task2_revision_s`, and `task3_diagnosis_s`.
   Keep `censored = true` rows visible in completion denominators rather than
   discarding failed attempts.
3. **Order-effect Stratification:** Report metrics both pooled and split by
   `workflow_order` (`1` vs `2`) so second-pass familiarity with the dual-arm
   geometry is visible.
4. **Strict repeat-use ratio:**
   - **Denominator:** All enrolled rows with `independent_user == true`
     (counted once per participant).
   - **Numerator:** Independent participants with `followup_status == "completed"`
     **and** `second_revision_artifact == "verified"`.
   - Participants who completed Tasks 1–3 in the guided session only, or whose
     follow-up state is `not_completed` or `unknown`, are excluded from the
     numerator and reported separately by follow-up state.

---

## 7. Pre-registered decision thresholds and record template

Set roadmap investment decisions against these pre-registered criteria before
inspecting cohort data—specifically governing whether engineering effort goes
next into **URDF/SDF importers ([#55](https://github.com/kinforge-dev/kinforge/issues/55)–[#57](https://github.com/kinforge-dev/kinforge/issues/57))**
or **reusable component authoring ([#47](https://github.com/kinforge-dev/kinforge/issues/47)–[#51](https://github.com/kinforge-dev/kinforge/issues/51))**:

| Outcome | Threshold criteria | Roadmap action |
| --- | --- | --- |
| **Go — prioritize component authoring ([#47](https://github.com/kinforge-dev/kinforge/issues/47)–[#51](https://github.com/kinforge-dev/kinforge/issues/51))** | Guided Tasks 1–3 completion `>= 80%` in `kinforge_json`; median Task 2 + Task 3 time or `escaped_errors` improves over `manual`; at least 3 independent participants verify a second revision on their own workcells without blocking on legacy XML import. | Invest in versioned components, mates, and workcell composition ([#47](https://github.com/kinforge-dev/kinforge/issues/47)–[#51](https://github.com/kinforge-dev/kinforge/issues/51)); update [assessment.md](assessment.md) Categories 1, 5, and 6. |
| **Revise — prioritize native importers ([#55](https://github.com/kinforge-dev/kinforge/issues/55)–[#57](https://github.com/kinforge-dev/kinforge/issues/57))** | Guided Tasks 2–3 show fewer `escaped_errors` or faster fault diagnosis than `manual`, **but** 30-day repeat use fails (`< 3` verified second-revision artifacts) with `missing_importer` / legacy URDF-SDF migration cited as the primary blocker. | Prioritize URDF/SDF reader and native revision comparison ([#55](https://github.com/kinforge-dev/kinforge/issues/55)–[#57](https://github.com/kinforge-dev/kinforge/issues/57)) before expanding JSON component features. |
| **Pause — fix core onboarding, schema UX, or diagnostics first** | Guided completion `< 60%` in `kinforge_json`, `escaped_errors` exceed `manual`, or Task 3 diagnosis fails to improve despite `KF201` pointer output. | Freeze new component and importer scope; fix the specific onboarding, schema, or CLI friction surfaced by `friction_tags` and re-run a validation cohort. |

### Decision record template

Copy and fill out one record per completed cohort (leave unfilled until data is
collected):

```markdown
## Adoption study decision record — Cohort <YYYY-QN>

- **Status:** <Proposed | Completed | Paused>
- **Review date:** <YYYY-MM-DD>
- **Kinforge version / commit:** `<version or 40-char SHA>`
- **Baseline tools pinned:** `<xacro / libsdformat / Python / OS versions>`
- **Anonymized dataset path:** `<relative path to committed CSV>`

### Cohort accounting

- **Independent participants enrolled:** `<N>`
- **Guided session completed (Tasks 1–3):** `<count / N>`
- **30-day follow-up states:** `completed = <n1>`, `not_completed = <n2>`, `unknown = <n3>`
- **Artifact-verified independent repeat use:** `<n_verified / N>` (excludes guided-session-only completions)

### Workflow comparison summary

| Workflow | Order | Task 1–3 completion | Escaped errors (total) | Median onboarding (s) | Median Task 2 revision (s) | Median Task 3 diagnosis (s) |
| --- | --- | --- | --- | --- | --- | --- |
| `manual` | pooled (`1` / `2`) | `<x/N>` | `<e>` | `<m (IQR)>` | `<m (IQR)>` | `<m (IQR)>` |
| `kinforge_json` | pooled (`1` / `2`) | `<x/N>` | `<e>` | `<m (IQR)>` | `<m (IQR)>` | `<m (IQR)>` |

### Decision

- **Threshold triggered:** `<Go (components #47-#51) | Revise (importers #55-#57) | Pause (core UX)>`
- **Top observed friction tags:** `<tag1 (count), tag2 (count), ...>`
- **Roadmap action & owner:** `<specific issues unblocked or paused>`
- **Assessment rows marked for update:** `[docs/assessment.md](assessment.md)` Categories 1, 2, 5, and 6 on `<YYYY-MM-DD>`.
```
