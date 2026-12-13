# Kinforge 1.1.1 release baseline

[Issue #7 (KF-001)](https://github.com/kinforge-dev/kinforge/issues/7) ·
[Roadmap #6](https://github.com/kinforge-dev/kinforge/issues/6) ·
[Reproduction commands](baseline-commands.md)

**The checkout and published wheel agree on all probes.** All three installs
passed the same 140 tests. They also share the missing quick-start input,
a broken completion command and the model defects below. Matching output
alone does not establish physical correctness.

## Revision and environment

- Branch `work`, clean at [`095860279b4ce743fe00090adbd4eb5c2a3b8a00`](https://github.com/kinforge-dev/kinforge/commit/095860279b4ce743fe00090adbd4eb5c2a3b8a00).
  Both `origin/main` and the remote main ref matched. Local tags were empty.
  The only remote tag was `v1.0` (peeled commit `90ea250`). No 1.1.1 tag
  establishes release provenance.
- History includes merged PRs [#1](https://github.com/kinforge-dev/kinforge/pull/1)
  through [#5](https://github.com/kinforge-dev/kinforge/pull/5).
  The [open PR query](https://github.com/kinforge-dev/kinforge/pulls?q=is%3Apr+is%3Aopen)
  returned none. [Open issues](https://github.com/kinforge-dev/kinforge/issues?q=is%3Aissue+is%3Aopen)
  were the roadmap and #7–70. These counts describe the audit snapshot.
- [Project metadata](../pyproject.toml) and both wheels declare Python
  `>=3.9`. [CI](https://github.com/kinforge-dev/kinforge/blob/095860279b4ce743fe00090adbd4eb5c2a3b8a00/.github/workflows/ci.yml#L20) lists 3.10, 3.11 and 3.12.
  This run used Linux, CPython 3.12.14, pip 25.0.1, Pydantic 2.14.4,
  argcomplete 3.9.1, defusedxml 0.7.1, pytest 9.2.0 and build 1.6.1.
  Other interpreters, including the declared floor, remain unverified.

## Compatibility matrix

Each install had a separate virtual environment. The wheel runs used copies
of the baseline tests and examples outside the checkout. Paths below use
`$audit` for the temporary directory and `SITE` for
`lib/python3.12/site-packages` inside each environment.

| Check | Editable source | Checkout wheel | [PyPI wheel](https://pypi.org/project/kinforge/1.1.1/#files) |
| --- | --- | --- | --- |
| Distribution version | 1.1.1 | 1.1.1 | 1.1.1 |
| Imported CLI | `/workspace/kinforge/kinforge/cli.py` | `$audit/candidate/SITE/kinforge/cli.py` | `$audit/published/SITE/kinforge/cli.py` |
| Unchanged suite | 140 passed | 140 passed | 140 passed |
| Top-level and build help | Exit 0 | Identical | Identical |
| README quick start | Exit 1, no file | Same | Same |
| Industrial arm with `--out arm.sdf` | Exit 0, SDF + sidecar | Same bytes | Same bytes |
| Document version `9.9` | SchemaValidationError, exit 1, empty CLI stderr | Same | Same |
| `completion --shell bash` | AttributeError, exit 1 | Same | Same |
| Four examples × two formats | 8 successful exports | All hashes match | All hashes match |

All suites emitted one `defusedxml.cElementTree` deprecation warning.
The [SDF comparisons](../tests/test_golden_sdf.py) parse and reserialize
XML for the simple arm, industrial arm and warehouse. The working tree
diff for [goldens](../tests/golden) was empty before and after pytest.
The separate cross-install comparison used raw output SHA-256 values.

### Wheel comparison

`python -m build` built the sdist and then the wheel from a clean
`git archive`. Setuptools warned about the TOML license table. Both
wheel installs passed `pip check`. The archives have the same 40 paths.
Only the generator line in `WHEEL` and its hash in `RECORD` differ.
All 25 Kinforge Python files, ten test modules, package metadata and entry
points match byte for byte. Neither wheel includes the two JSON schemas,
examples, golden files or a standalone license file.

| kinforge-1.1.1-py3-none-any.whl | setuptools | SHA-256 from the first run |
| --- | --- | --- |
| Checkout | 84.2.1 | `3c24f2f59bf58eeb7a2781e5af335b107a32508e6a851338e8777a3762533564` |
| PyPI, verified against [release metadata](https://pypi.org/pypi/kinforge/1.1.1/json) | 80.9.0 | `ae0010495511272778285578aa3563e1d01aaf8b9e34e208a85d38d165f5cb2a` |

A second checkout build produced SHA-256
`de925331b18b1d3febf1f4a12489519a1b5a86de540bdf17137af9fd9537471b`.
All 40 unpacked members matched the first build byte for byte. ZIP timestamps
differed on the five `.dist-info` members.

### Installed help

`kinforge --help` and `kinforge build --help` printed the following in all three environments.

```text
usage: kinforge [-h] {build,completion} ...

positional arguments:
  {build,completion}
    build             Build model from JSON
    completion        Show shell completion setup instructions

options:
  -h, --help          show this help message and exit

usage: kinforge build [-h] --out OUT [--format {sdf,urdf}] input

positional arguments:
  input                Input JSON file

options:
  -h, --help           show this help message and exit
  --out OUT            Output file (.sdf or .urdf)
  --format {sdf,urdf}
```

### Command outcomes

Both the [README](../README.md#quick-start) and PyPI description name
`examples/kuka_like_arm_v1.json`. That path is absent from the checkout.
`kinforge build examples/kuka_like_arm_v1.json --out arm.sdf` returned 1
with empty stderr and this stdout line in each environment.

```text
❌ Failed to read JSON: [Errno 2] No such file or directory: 'examples/kuka_like_arm_v1.json'
```

Separately, `kinforge build examples/industrial_arm.json --out arm.sdf`
wrote `arm.sdf` and `arm.arm1.joint_states.json`. The latter contained
`joint_2_shoulder_pitch = 0.7`, `joint_3_elbow_pitch = -1.0` and
`joint_4_wrist_pitch = 0.4`. The industrial arm uses schema `1.0`, as does
the warehouse. The simple and complex arms use `0.1`.

For `{"version":"9.9"}`, the loader raised `kinforge.errors.SchemaValidationError`.
`kinforge build unknown.json --out unknown.sdf` wrote no file. The
[CLI logger](https://github.com/kinforge-dev/kinforge/blob/095860279b4ce743fe00090adbd4eb5c2a3b8a00/kinforge/cli.py#L22) sent this line to stdout in all three runs.

```text
❌ Unsupported version '9.9' (expected '0.1' or '1.0')
```

`kinforge completion --shell bash` printed a traceback on stderr ending in
`AttributeError: 'Namespace' object has no attribute 'input'`.
[Dispatch](https://github.com/kinforge-dev/kinforge/blob/095860279b4ce743fe00090adbd4eb5c2a3b8a00/kinforge/cli.py#L49) reads the build argument for either command.

## Source map

| Area | Entry points and evidence |
| --- | --- |
| Input | [Loader](../kinforge/parser/loader.py) selects [0.1](../kinforge/parser/models_v0.py) or [1.0](../kinforge/parser/models_v1.py). The [separate validator](../kinforge/parser/validator.py) handles only v0. The [JSON schemas](../kinforge/schema) are separate from the runtime models. |
| Compilation | [v1](../kinforge/compiler/compiler_v1.py) delegates to [v0](../kinforge/compiler/compiler_v0.py) and restores initial joints on [compiled instances](../kinforge/compiler/compiled.py). Calling `graph()` triggers [graph validation](../kinforge/model/graph.py). |
| Output | [CLI](../kinforge/cli.py) selects [SDF](../kinforge/exporters/sdf.py) or [URDF](../kinforge/exporters/urdf.py) and writes state sidecars. |
| Fixtures | [Examples](../examples/README.md), [CLI tests](../tests/test_cli.py), [compiler tests](../tests/test_compiler.py), [exporter tests](../tests/test_exporters.py), [URDF tests](../tests/test_urdf.py) and [SDF goldens](../tests/test_golden_sdf.py). |
| Automation | [CI](../.github/workflows/ci.yml), [coverage](https://github.com/kinforge-dev/kinforge/blob/095860279b4ce743fe00090adbd4eb5c2a3b8a00/.github/workflows/coverage.yml), [quality](https://github.com/kinforge-dev/kinforge/blob/095860279b4ce743fe00090adbd4eb5c2a3b8a00/.github/workflows/code-quality.yml), [security](https://github.com/kinforge-dev/kinforge/blob/095860279b4ce743fe00090adbd4eb5c2a3b8a00/.github/workflows/security.yml) and [release](../.github/workflows/release.yml). |

## Downstream evidence

The following statuses apply to each listed KF task at this revision.
**Broken** identifies a contradiction or reproduced defect. **Missing**
identifies absent functionality in the cited area. **Unknown** means the
acceptance check was outside this audit. **Verified** covers only the
specific behavior tested. The [roadmap](https://github.com/kinforge-dev/kinforge/issues/6)
defines the proposed work. No downstream issue is marked complete here.

| KF | Status | Evidence at the baseline |
| --- | --- | --- |
| 002 | Verified locally, broken in CI | Three [golden tests](../tests/test_golden_sdf.py) verified locally. [CI](https://github.com/kinforge-dev/kinforge/blob/095860279b4ce743fe00090adbd4eb5c2a3b8a00/.github/workflows/ci.yml#L37-L42) and [coverage](https://github.com/kinforge-dev/kinforge/blob/095860279b4ce743fe00090adbd4eb5c2a3b8a00/.github/workflows/coverage.yml) overwrite expected files before testing. |
| 003 | Verified installs, broken packaging | Both [wheel installs](#wheel-comparison) work on 3.12 but omit schema resources. Standalone sdist installation remains unknown. |
| 004 | Broken | [Matrix](https://github.com/kinforge-dev/kinforge/blob/095860279b4ce743fe00090adbd4eb5c2a3b8a00/.github/workflows/ci.yml#L20) omits 3.9. [Type checking](https://github.com/kinforge-dev/kinforge/blob/095860279b4ce743fe00090adbd4eb5c2a3b8a00/.github/workflows/code-quality.yml#L31-L34) ignores failure. Hosted jobs were not run. |
| 005 | Missing | [Exception classes](../kinforge/errors.py) carry no structured codes or input paths. See [stdout](#command-outcomes). |
| 006 | Broken | [v0 schema](../kinforge/schema/v0.json) permits a box without size. The [runtime model](../kinforge/parser/models_v0.py) requires size. |
| 007 | Broken | [Repeating arm1](baseline-commands.md#regression-probes) leaves just one instance without an error. |
| 008 | Broken | [Changing the declared root](baseline-commands.md#regression-probes) to arm_link succeeds while the graph root remains arm_base. |
| 009 | Broken | [Adding a reverse joint](baseline-commands.md#regression-probes) yields zero roots. [DFS](../kinforge/model/graph.py) visits none and returns successfully. |
| 010 | Broken | [Compilation](baseline-commands.md#regression-probes) accepts a zero axis and shoulder pitch 99 despite [limits of ±2](../examples/industrial_arm.json). |
| 011 | Missing | [Implicit and explicit compilation](../kinforge/compiler/compiler_v0.py) return separately without calling [graph validation](../kinforge/compiler/compiled.py). |
| 012 | Broken | [Two arms](baseline-commands.md#regression-probes) produce six links per SDF model, including both tools and names like `arm1/arm2/arm_base`. |
| 013–014 | Missing | [Transform helpers](../kinforge/utils/transforms.py) format strings. [Compiled state](../kinforge/compiler/compiled.py) stores defaults without resolving poses. |
| 015 | Missing | [Examples](../examples) contain no asymmetric dual-arm fixture. |
| 016 | Unknown | [Matching outputs](#compatibility-matrix) cover fixed inputs. No order permutations or interrupted [writes](../kinforge/cli.py) tested. |
| 017 | Broken | [Completion fails](#command-outcomes) and [help](#installed-help) lacks validate. |
| 018–021 | Missing | No inspect or diff in the [CLI](../kinforge/cli.py) or semantic comparison in the [compiler](../kinforge/compiler). |
| 022 | Missing | [Dispatch](../kinforge/cli.py) calls exporters directly without a shared capability check. |
| 023 | Missing | [Installed commands](#installed-help) cannot run the proposed review workflow. |
| 024 | Unknown | No manual comparison study conducted on the [examples](../examples). |
| 025–026 | Missing | [Body](../kinforge/model/body.py) carries mass without center of mass, tensor or primitive inertia calculation. |
| 027 | Unknown | [SDF tests](../tests/test_golden_sdf.py) use XML comparisons. No libsdformat run. |
| 028 | Broken | [SDF world probe](baseline-commands.md#regression-probes) shows shared contents across models. |
| 029 | Unknown | No Gazebo run against [exported models](#compatibility-matrix). |
| 030 | Broken | [One URDF](baseline-commands.md#regression-probes) contains both `arm1/arm_base` and `arm2/arm_base` as roots. |
| 031–032 | Unknown | No independent ROS kinematics or cross-target simulator run on [these exports](#compatibility-matrix). |
| 033–036 | Missing | [CLI](#installed-help) has no model lint or declarative test commands. |
| 037–039 | Missing | [Model](../kinforge/model) and [utilities](../kinforge/utils) lack world bounds, distance and overlap analysis. |
| 040 | Missing | No semantic review summary in [workflows](../.github/workflows). |
| 041–045 | Missing | [Input models](../kinforge/parser) and [compiler](../kinforge/compiler) lack versioned components, mating, bundling and locks. |
| 046–047 | Missing | No conveyor or palletizing cell in [examples](../examples). |
| 048 | Broken | The [published quick start](#command-outcomes) fails on the absent input. |
| 049–051 | Missing | [Loader](../kinforge/parser/loader.py) reads JSON only. No native URDF/SDF review path. |
| 052 | Unknown | Internal imports work in [probes](baseline-commands.md#regression-probes). No public API compatibility assessment. |
| 053–055 | Unknown | [Existing suite](../tests) passed. Generated stress cases, scaling and resource limits were not assessed. |
| 056 | Missing | [Help](#installed-help) offers no migration command. |
| 057 | Unknown | [Coverage workflow](https://github.com/kinforge-dev/kinforge/blob/095860279b4ce743fe00090adbd4eb5c2a3b8a00/.github/workflows/coverage.yml) exists. Branch coverage and release thresholds were not evaluated. |
| 058 | Missing | No separate dry run in the [release workflow](../.github/workflows/release.yml). [Rebuild](#wheel-comparison) changed archive bytes. No publication attempted. |
| 059–060 | Unknown | No adoption study or scoring review in this [technical audit](#compatibility-matrix). |
| 061–064 | Unknown | Conditional [roadmap experiments](https://github.com/kinforge-dev/kinforge/issues/6) were not evaluated. |

## Handoff

After review of #7, the next eligible tasks in order are
[#8 (KF-002), protect reference fixtures](https://github.com/kinforge-dev/kinforge/issues/8)
and [#9 (KF-003), check distribution installs](https://github.com/kinforge-dev/kinforge/issues/9).
Keep the observed defects separate from expected behavior when reviewing fixtures.
