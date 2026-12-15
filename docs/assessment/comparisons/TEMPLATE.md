# Comparison record: `<task-id>` against `<tool>`

> A template. Replace every `<...>`; delete this note. A field that was not measured says
> `not measured`. Do not invent values: a record with example values is not a record.

## What was compared

| Field | Value |
| --- | --- |
| Task | `<task id and title from the #30 sheet>`, sheet at `<permalink to the sheet>` |
| Task sheet commit | `<40-character commit that holds the sheet>` |
| Kinforge | `<commit or release>` |
| Other tool | `<name>` `<exact version>` |
| Operating system and Python | `<os version>`, Python `<version>` |
| Check used for both sides | `<the oracle: command or test, with its path>` |

## Commands

```bash
# Kinforge side
<exact commands, copy-pastable>

# Other tool's side
<exact commands, copy-pastable>
```

## Results

| Measure | Kinforge | Other tool | How measured |
| --- | --- | --- | --- |
| Completed the task | `<yes / no / not measured>` | `<yes / no / not measured>` | `<check>` |
| Escaped errors (found by the check, not by the author) | `<count / not measured>` | `<count / not measured>` | `<check>` |
| Steps or commands | `<count / not measured>` | `<count / not measured>` | `<method>` |
| Elapsed time (and what it includes) | `<seconds / not measured>` | `<seconds / not measured>` | `<method>` |

## Conclusion

| Field | Value |
| --- | --- |
| Status | `<Verified / Contradicted / Partial / Unassessed>` |
| What the result supports | `<one or two sentences, limited to this task>` |
| What it does not support | `<what a reader must not conclude>` |
| Evidence | `<permalinks to the inputs, outputs and logs>` |
| Reviewer | `<maintainer name, or "pending">` |
| Reviewed | `<YYYY-MM-DD, or "pending">` |
