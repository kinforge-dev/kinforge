# Lock file

`kinforge lock FILE` writes `<stem>.lock.json` beside the document: the SHA-256 of the
document, of every component file it declares and of every local mesh it uses.
`kinforge build FILE --frozen` verifies those digests before compiling anything and
refuses to build (exit 1, nothing written) when one differs. The lock never holds a
Python package version (`pip` lock files cover those) or an absolute path, so a project
copied to another directory still verifies.

```bash
kinforge lock cell.json            # writes cell.lock.json
kinforge build cell.json --out cell.sdf --frozen
```

The file is named after the document (`cell.json` gives `cell.lock.json`): one lock per
document, because several documents can share a directory. (The roadmap issue #51 said
`kinforge.lock.json`; one fixed name per directory would make two documents overwrite
each other's lock, so this format deliberately differs.) `--lock PATH` chooses another place
(paths inside the lock are then relative to that file's directory).

## Format (`kinforge.lock/1`)

```json
{
  "assets": [
    { "path": "meshes/roller.stl", "sha256": "…", "uri": "meshes/roller.stl",
      "used_by": ["roller@1"] }
  ],
  "components": [
    { "depends_on": [], "id": "roller@1", "path": "parts/roller.component.json",
      "sha256": "…", "version": "1" }
  ],
  "document": { "path": "cell.json", "sha256": "…" },
  "format": "kinforge.lock/1",
  "kinforge_interpretation": { "document_version": "1.1", "profile": "components/1" },
  "unlocked": ["package://robot/far.dae"]
}
```

- **Digests.** The document and component files are hashed as canonical JSON (sorted
  keys, compact separators), so reformatting a file never invalidates the lock while
  any changed value does. Meshes are hashed as bytes.
- **`kinforge_interpretation`** is the document version and a profile string
  (`components/1`: component file format 1, local files). It names how Kinforge reads
  the inputs, not which package version did.
- **`components`** are sorted by `id` (`name@version`). `depends_on` is empty today
  because components cannot include components; it exists so nesting needs no format
  change.
- **`assets`** are the local meshes (relative paths and `file:` URIs inside the
  document's directory), sorted by `uri`; `used_by` is `document` or the component ids
  whose files reference the mesh.
- **`unlocked`** lists external mesh URIs that cannot be hashed (`package://`, remote
  and absolute paths). A reader sees what the lock does not cover. A local mesh that is
  missing, unreadable or outside the document's directory is an error (`KF106`,
  `KF107`), not an unlocked entry.
- The file is written with the same serializer settings as other artifacts (sorted
  keys, two-space indent, trailing newline), so a second `kinforge lock` of unchanged
  inputs is byte-identical, whatever `PYTHONHASHSEED` is.

## Verification

`--frozen` reports each difference as `KF112` with the first dependency chain and both
digests, for example

```
cell.json -> roller@1 -> meshes/roller.stl: locked 3f2a9c1d04ab, now 91be07c2d5ee
```

An entry that is only in the lock or only on disk shows `absent` for the missing side.
A missing, unreadable or malformed lock is `KF111`. `--frozen` never writes the lock;
run `kinforge lock` to accept a change.
