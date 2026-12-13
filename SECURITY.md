# Security policy

Kinforge compiles versioned JSON robot and world specifications into SDF, URDF, and joint-state files. Validating or compiling an untrusted JSON document must not execute code, write outside the requested output directory, or inject unescaped XML into exported artifacts. Please report security problems privately.

## How to report

**Use GitHub's private vulnerability reporting:** open the repository's **Security** tab and click **Report a vulnerability** (`https://github.com/kinforge-dev/kinforge/security/advisories/new`). Only the maintainers see the report, and the fix is coordinated there before anything is made public.

If that button isn't available, open an issue that says only that you have a security report and how to reach you, with no vulnerability details. Don't put an exploit in a public issue or pull request.

A useful report says:
- what an untrusted input or workflow trigger can make Kinforge do, and what boundary you expected to prevent it;
- the Kinforge version (`python -c "import importlib.metadata as m; print(m.version('kinforge'))"` or `git rev-parse HEAD`), your Python version (`python -VV`), and your OS;
- the smallest input JSON document and the exact CLI command or Python call that reproduces it.

We aim to reply within a week. Fixes ship as a patch release on the supported minor version, and the release notes credit you if you want them to.

## In scope

- **Code execution or unsafe deserialization from input documents:** a crafted JSON specification (or XML parsed during export verification) that triggers arbitrary code execution, command execution, XML external entity expansion (XXE), or unexpected network access during `load_document`, compilation, `kinforge validate`, or `kinforge build`.
- **Path traversal or overwrite outside the output directory:** a crafted input document (for example through instance names used to derive `<stem>.<instance>.joint_states.json` sidecar paths) or a flaw in `write_artifacts` (`kinforge/exporters/artifacts.py`) that writes, overwrites, or removes files outside the target output directory, follows a destination symlink, or overwrites the source input file.
- **XML injection in exported files:** strings in names, namespaces, mesh URIs, or fields that escape element or attribute context or emit illegal control characters to inject arbitrary XML tags, attributes, or processing instructions into generated `.sdf` or `.urdf` outputs.
- **The release and CI workflows** (`.github/workflows/`): anything that lets a pull request or an outside party publish a package, modify protected branches or tags, tamper with build artifacts, or read a secret.

## Out of scope

- **Vulnerabilities in downstream simulators or asset loaders** (Gazebo, `libsdformat`, ROS / `urdfdom`, mesh parsers): Kinforge passes mesh URIs as declarative strings without fetching or parsing mesh files. Report simulator parser bugs triggered by well-formed SDF/URDF or untrusted mesh files to that simulator project.
- **Local resource exhaustion from huge local inputs** when running the CLI on your own files (such as multi-gigabyte JSON documents exhausting memory), unless a small input causes disproportionate amplification (for example XML entity expansion or catastrophic regex backtracking).
- **Modeling, kinematics, or schema-validation bugs** that don't cross a security boundary (such as a wrong pose calculation or a missed physical check): please open a regular bug issue.
- **Vulnerabilities in upstream dependencies** (`pydantic`, `defusedxml`, `argcomplete`, CPython): report them upstream, and tell us if Kinforge should raise a dependency bound.

## Supported versions

Only the **latest minor release** (currently `1.1.x`) receives security fixes, as patch releases. Older minor or major releases don't receive patches; upgrade to the latest supported release.
