# Component distribution policy

## Problem and current state

A workcell author should be able to reuse an equipment definition in another
repository and rebuild it later with the same dimensions, placement semantics,
and mesh bytes. Today, reuse is limited to assemblies defined in the same JSON
document. Mesh URIs are passed through to export, so identical XML can still
refer to different files on two machines. [Assemblies](schema.md#assemblies),
[build output determinism](build-outputs.md), [asset management (#50)][assets].

**Status.** Components (#47), repeat expansion (#48), attachments (#49), asset
resolution and bundling (#50), locks (#51) and the parametric conveyor (#52) are
implemented; the local archive pilot below is implemented too
([the archive format](component-archive.md)). The release rehearsal (#64) and the
adoption assessment (#66) are still open. The component model defines a versioned template with typed
parameters and named ports. Bounded repeat expansion would generate stable
identities for parts such as conveyor rollers. Port-based attachment would
define placement relative to the consuming workcell. An exchange format should
preserve these declarations and their inputs so the same compiler profile can
resolve them on either machine. [Components (#47)][components],
[repeat expansion (#48)][repeat], [attachments (#49)][attachments],
[asset bundling (#50)][assets], [locks (#51)][locks].

## Constraints

- **Offline builds.** Separate acquisition from compilation. A checkout,
  local mirror, or pre-fetched archive must contain the entire dependency and
  asset set before a build starts. Resolve references relative to their owner
  or an explicit local package root. Fail on missing inputs, remote references
  during a build, or paths that escape approved roots. [Asset resolution (#50)][assets].
- **Reproducibility and integrity.** Pin the component and asset closure and
  the schema and compiler interpretation profile. Verify SHA-256 digests
  against a trusted lock or release record before compiling. A mismatch should
  name the dependency path and show expected and actual digests. Keep updates
  explicit and reviewable. A digest verifies bytes against an expected value.
  Publisher identity and redistribution rights require separate evidence.
  [Frozen verification (#51)][locks].
- **Mesh licences and provenance.** Record the owner, source URL or upstream
  revision, SPDX licence expression, and required notices for each distributed
  file. Confirm redistribution rights for meshes and any accompanying
  textures or materials. Exclude assets whose rights are unclear and list them
  in the distribution checklist. The Kinforge project's Apache 2.0 notice
  applies to the project. Each third-party asset needs its own licence review.
  Maintainers must agree how licence texts and attribution will ship before
  the first third-party bundle. [Project licence](../LICENSE),
  [asset manifest (#50)][assets].
- **Data only.** Treat definitions and archives as untrusted data. Parameter
  binding, repeats, attachments, and fixture checks use built-in declarative
  operations. Prohibit scripts, plug-ins, installer hooks, and shell
  evaluation from component files. Reject archive members with absolute or
  escaping paths, duplicate destinations, links, or special file types, and
  bound expanded size and file count. [Component binding (#47)][components],
  [bounded expansion (#48)][repeat], [attachment resolution (#49)][attachments].

## Distribution options

| Option | Reproducibility | Ownership and moderation | Operational effort | Offline path |
| --- | --- | --- | --- | --- |
| Vendor in the project repository | Strong for committed bytes. Updates and provenance need review, and copies can drift across projects. | Project owners control intake and review licences in ordinary code review. | Low service cost. Large meshes grow the repository, and updates are manual. | Build from a complete checkout with model and assets present. |
| Git reference pinned to a full commit | Strong if the exact tree and any nested dependencies or large-file objects are available locally. A branch or tag can move. | Upstream maintainers own releases. Consumers review provenance, licences, and each changed pin. | Low to moderate. Fetching and mirroring commits adds setup, and an upstream can disappear. | Fetch explicitly, materialize the full tree, and mirror or vendor it for offline use. |
| Downloadable archive with a lock | Strong once the archive digest and all transitive inputs are pinned and verified. Portable bytes reduce dependence on Git history. | Publisher owns each release. Consumers approve the digest and can exchange archives privately. | Moderate. Requires deterministic packaging, verification, licence review, and a release rehearsal. | Acquire or transfer an archive ahead of time, verify and unpack locally, then build from the locked inputs. |
| Hosted registry | Conditional on immutable releases, a digest-pinned lock, and a complete local mirror or cache. Discovery alone adds no build guarantees. | Publishers need identity and namespaces. Operators handle abuse, disputes, takedowns, and publisher compromise. | High ongoing effort for storage, availability, incident response, and governance. | Prefetch the complete locked closure and use the same local verification path as archives. |

## Local archive pilot (implemented)

After locks and the conveyor example land and the release rehearsal provides
evidence, use one conveyor archive to test exchange between repositories.
The layout is implemented in `kinforge.components.archive` and specified in
[the archive format](component-archive.md); the differences from the proposal below
are listed there (the fixture sits at the package root, not under `tests/`, because a
document may only load component files from its own directory). [Locks (#51)][locks],
[conveyor example (#52)][conveyor], [release rehearsal (#64)][rehearsal].

| Archive member | Proposed contents |
| --- | --- |
| `component.json` | Name, version, supported schema versions, typed parameters, owner, source URL, and a manifest of payload paths with SPDX licence expressions and SHA-256 digests. |
| Component definitions and `assets/` | Declarative model files and locally resolved resources, plus the licence texts and notices they require. |
| `kinforge.lock.json` | The reproducible input closure and compiler interpretation from the planned lock format. |
| `tests/` | A data-only component fixture and expected world poses for a compatibility check. |

Use relative member paths, sorted archive entries, fixed timestamps, and
normalized permissions. Record the digest of the complete archive in a trusted
release record, outside the archive. Reuse the lock verifier for component and
asset digests and the asset resolver for local paths. Keep lock verification
ahead of compilation and export. [Asset bundling (#50)][assets],
[lock verification (#51)][locks].

The release rehearsal should unpack in a new directory with networking
disabled, verify the lock, and build the fixture against the recorded poses.
Changing one asset byte should stop the build with the file name and both
digests. Removing a licence entry should identify the file in the
distribution checklist and block redistribution. These are pilot acceptance
criteria. [Conveyor example (#52)][conveyor], [release rehearsal (#64)][rehearsal].

### What the pilot established

`tests/test_component_archive.py` runs the pilot's acceptance criteria on the conveyor:

| Criterion | Result |
| --- | --- |
| Pack, move to another directory (with a space), unpack and verify offline | passes: the lock verifies and the fixture's expected roller positions hold; no network is used anywhere in the path |
| Deterministic bytes | the same files give the same archive; entries sorted, mtime 0, uid and gid 0, mode 0644, no compression |
| One asset byte changed | `unpack` stops before writing anything (`KF121`), naming the file with the recorded and the actual digest; after unpacking, a changed byte is `KF112` from the lock verifier with the dependency chain |
| Licence entry missing | `distribution_checklist` lists the file ("no SPDX licence recorded") |
| Unsafe archives | absolute, escaping, backslash, drive and duplicate member paths, links, devices, directories, members the manifest does not list or misses, an existing non-empty destination, and file count and size bounds are refused (`KF120`/`KF121`) before any file is written |
| Data only | files named `hook.py` or `run.sh` arrive as data and are never imported or run |
| Reuse of the lock | the fixture's lock is `kinforge.lock.compute_lock` and verification is `verify_lock`; there is no second hashing path for models or assets |

The whole-archive digest is returned by `pack` and can be checked by `unpack(expected_sha256=...)`;
recording it in a trusted release record outside the archive is the publisher's job.

### Open decisions for the owner

- **A named maintainer.** The registry criteria below need one (and a backup). The
  pilot needs none, because it hosts nothing; the owner decides who accepts that
  responsibility before any hosting is considered. Not named here.
- **How licence texts and notices ship** with the first third-party asset (the project
  bundles none today; the conveyor and the palletizing cell use primitives only).
- **Demand evidence** (#66). Until two independent teams show the recurring problems
  described in criterion 1, nothing here changes the recommendation.

## Recommendation and registry decision

**Start with vendoring. Locked archives are piloted and work offline (above); use them
for exchange between repositories. Defer a hosted registry.** Vendoring gives early users a reviewable snapshot
and a direct offline path. A pinned Git commit can make upstream updates
traceable when teams already share repositories. Archives are the next
useful test because they exercise portable exchange and verification while
leaving distribution with existing release channels.

Reconsider a registry only when all of the following are true.

1. **Demonstrated demand.** As a proposed threshold, at least two independent
   teams have reused components from another publisher across at least two
   release cycles and documented recurring discovery or update problems that
   pinned Git or archive distribution could not adequately address. Record
   that evidence in the adoption assessment. [Assessment (#66)][assessment].
2. **A working local path.** The conveyor exchange passes the offline,
   integrity, and licence checks above, and the release rehearsal documents
   recovery and compatibility. Registry delivery must use the same immutable
   archive and lock verification path. [Locks (#51)][locks],
   [conveyor (#52)][conveyor], [release rehearsal (#64)][rehearsal].
3. **Accountable operations.** The decision record names a maintainer who
   accepts responsibility and a backup, with an operating budget and agreed
   policies for publisher verification, namespace disputes, licence and abuse
   reports, compromised releases, retention, and recovery. Existing offline
   builds need a documented path through outages or removals. Assign the
   owners before committing to hosting. [Distribution decision (#70)][decision].

[components]: https://github.com/kinforge-dev/kinforge/issues/47
[repeat]: https://github.com/kinforge-dev/kinforge/issues/48
[attachments]: https://github.com/kinforge-dev/kinforge/issues/49
[assets]: https://github.com/kinforge-dev/kinforge/issues/50
[locks]: https://github.com/kinforge-dev/kinforge/issues/51
[conveyor]: https://github.com/kinforge-dev/kinforge/issues/52
[rehearsal]: https://github.com/kinforge-dev/kinforge/issues/64
[assessment]: https://github.com/kinforge-dev/kinforge/issues/66
[decision]: https://github.com/kinforge-dev/kinforge/issues/70
