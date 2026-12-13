# Changelog fragments

One file per change, so that pull requests never edit the same lines of
`CHANGELOG.md`. Add `changelog.d/<number>.<type>.md`:

- `<number>` is the issue or pull request number (`47`), or `+short-slug` when
  there is none (`+faster-diff`).
- `<type>` is `added`, `changed`, `fixed`, `removed` or `security`.
- The content is the entry as Markdown, usually a bold title, a colon and the
  user-visible effect. Do not start it with `- `; the bullet is added for you.

```markdown
**`kinforge diff` reads URDF files (#57):** two `.urdf` files are compared by link and joint name; exit status 7 means the comparison is inconclusive.
```

`python scripts/collect_changelog.py` previews the entries. At release,
`python scripts/collect_changelog.py --release X.Y.Z` folds them, with whatever
is still under `[Unreleased]`, into a dated section and deletes them. A change
that needs no entry (tests, CI, docs only) leaves this folder alone; a pull
request that changes `kinforge/` needs a fragment or the `no changelog` label.
