# Component package archive

A component can move between repositories as one archive that carries its definition,
its assets, its licences and a fixture that proves it still works. The archive is a
deterministic, uncompressed tar of data files. Nothing in it is imported, executed or
installed, and every file is verified against its SHA-256 before anything is written.
This is the local exchange pilot of [the distribution policy](component-distribution.md);
nothing here hosts, publishes or registers anything.

```python
from kinforge.components import check_package, distribution_checklist, pack, read_manifest, unpack

digest = pack("conveyor package", "conveyor.tar")             # whole-archive SHA-256
checklist = distribution_checklist(read_manifest("conveyor.tar"))   # files without a licence
unpack("conveyor.tar", "somewhere/else", expected_sha256=digest)    # verify, then write
problems = check_package("somewhere/else")                    # lock + fixture poses; [] is good
```

## Command line

```bash
kinforge component pack "conveyor package" --out conveyor.tar     # prints the archive's sha256
kinforge component unpack conveyor.tar --out elsewhere --sha256 <digest>
kinforge component check conveyor.tar --sha256 <digest>           # or an unpacked directory
```

`check` verifies every digest, the fixture's lock and its expected poses, and the licence
checklist; it exits 1 when any of them fails (`--allow-unlicensed` waives the licence
entries) and 0 with `name@version: ok (N files)` otherwise. `unpack` writes nothing when a
digest differs. Given a directory, `check` also rejects a changed, missing or extra file.

## The package directory

```text
conveyor package/
  component.json                       # the authored manifest (below)
  parts/parametric_conveyor.component.json
  assets/guard.stl                     # anything the component references
  fixture.json                         # a document that places the component
  fixture.tests.json                   # `kinforge test` suite: the expected poses
```

The fixture sits at the package root, next to `parts/` and `assets/`, because a document
may only load component files and meshes from its own directory. `pack` adds
`fixture.lock.json`, the [lock](lock.md) of the fixture (the digests of the document, the
component files and every local mesh).

### `component.json` (authored)

| Key | Meaning |
| --- | --- |
| `format` | `"kinforge.component-package/1"` |
| `name`, `version` | the component's name and version (digits and dots) |
| `schema_versions` | document versions the fixture was checked with, for example `["1.1"]` |
| `owner`, `source_url` | who is responsible for it and where it comes from (non-empty text) |
| `licenses` | optional map of a member path to an SPDX licence expression (`Apache-2.0`, `CC-BY-4.0 AND MIT`) |
| `fixture` | `{"document": ..., "suite": ...}`, member paths of the fixture and its test suite |

Unknown keys, a malformed version, an empty owner, a licence that is not an SPDX-style
expression and a `licenses` entry for a file the package lacks are `KF120` when packing.

### What the archive adds

`component.json` in the archive is the authored manifest plus `files`: every other member
with its `size`, `sha256` and `license` (or `null`), sorted by path. It is the first
member; the rest follow in sorted order with mtime 0, uid and gid 0, mode 0644, USTAR
format, no compression, so the archive depends only on the files.

## Verification

| Step | Failure |
| --- | --- |
| `unpack(..., expected_sha256=...)` compares the whole archive with a trusted release record first | `KF121` with both digests |
| the archive file is at most 130 MiB, checked before it is read; every member is read into memory and checked: regular files only, relative POSIX paths without `..`, empty, backslash, `:` or drive segments, control or bidirectional characters, Windows device names (`CON`, `NUL`, `COM1`...) or segments ending in a dot or space, at most 240 characters a path and 120 a segment, no duplicates, no two paths that are one file on a case-insensitive or Unicode-normalizing filesystem, no file that is also another path's directory, at most 1000 files, 32 MiB a file and 128 MiB in total | `KF120` for an unsafe or malformed member, before anything is written |
| the manifest's file paths and its fixture `document` and `suite` follow the same rules, and the fixture document, its lock and its suite must be files the package lists; `check` reads the manifest through the same validation | `KF120` |
| every digest is compared with the manifest, and listed and present members must agree | `KF121`, one diagnostic per file, such as `assets/guard.stl changed: recorded 3f2a9c1d04ab, now 91be07c2d5ee` |
| the destination must not exist or must be an empty directory | `KF120` |
| `check_package` verifies the fixture's lock (`kinforge.lock`) and runs its suite | `KF112` (the lock verifier's message and dependency chain) or `KF122` (the suite did not pass) |

`distribution_checklist(manifest)` returns one item per file with no licence entry. A
package with an unresolved item must not be redistributed until the licence is recorded.

## Not covered

An archive proves that bytes are the bytes the manifest lists, not who made them or that
they may be redistributed; publisher identity and licence review stay outside it (see the
policy).
