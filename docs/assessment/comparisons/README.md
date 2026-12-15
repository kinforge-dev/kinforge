# Paired comparisons

Like-for-like task comparisons of Kinforge against native SDF, `xacro`-built URDF and
any other relevant tool, kept apart from the [assessment](../../assessment.md) so that a
row there can link to a dated, versioned record.

**Nothing has been compared yet.** This folder holds the rules and a template. The task
set comes from [#30](https://github.com/kinforge-dev/kinforge/issues/30) (the internal
paired baseline); it is not redefined here, and this folder does not contain a second
benchmark. When #30 publishes its task sheets, each comparison goes in its own folder.

## Rules

1. **One folder per comparison**, named `<task-id>-<tool>` after the task id of the #30
   sheet and the tool compared with Kinforge (for example `T2-xacro`). It holds a
   `record.md` written from [TEMPLATE.md](TEMPLATE.md) and the inputs and outputs it
   cites. Files that are generated are marked as such.
2. **Pin everything**: the Kinforge commit, the other tool and its version, the
   operating system and the Python version, and the exact commands. A comparison with an
   unpinned version is not a record.
3. **Same task, same inputs, same checks.** Both sides get the task sheet verbatim and are
   judged by the same check (an oracle in the repository, not an opinion).
4. **Separate capability from adoption.** A comparison reports what each tool can do on
   the task: correctness, escaped errors, steps, time. It reports no stars, downloads or
   opinions.
5. **Report what was not measured.** A field that was not measured says `not measured`,
   never a guess; a run that did not finish is recorded as such, not as zero.
6. **No total and no rating.** A record states its result, its status (`Verified`,
   `Contradicted`, `Partial` or `Unassessed`, as defined in the assessment) and a link to
   the evidence. It does not add up categories.
7. **Maintainers publish.** A record is a draft until a maintainer has reviewed it; the
   reviewer and the date are in the record. Study participants are anonymized under
   [adoption-study.md](../../adoption-study.md).

## Index

| Record | Task ([#30](https://github.com/kinforge-dev/kinforge/issues/30)) | Tool and pinned version | Status | Reviewed |
| --- | --- | --- | --- | --- |
| *(none: no comparison has been run)* | | | | |
