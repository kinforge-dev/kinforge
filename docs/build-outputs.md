# Reproducible build outputs

The CLI writes files and logs progress to the terminal. Use a regular
filename for `--out`. The special path `-` is unsupported. The suffix
selects SDF or URDF unless `--format` is set. The URDF robot name defaults
to the filename stem, so keep that stem constant when comparing builds.
Each placement with initial positions writes a separate
`<stem>.<instance>.joint_states.json` file. A later build with fewer
placements leaves unrelated and previously generated files alone.

## Comparing builds

From the checkout with Kinforge installed, run the following using Bash.

```bash
work=$(mktemp -d)
for seed in 1 2; do
  for fmt in sdf urdf; do
    PYTHONHASHSEED=$seed python -m kinforge.cli build examples/dual_arm.json \
      --out "$work/$seed/$fmt/cell.$fmt"
    (cd "$work/$seed/$fmt" && sha256sum *) > "$work/$seed-$fmt.sha256"
  done
done
diff -u "$work/1-sdf.sha256" "$work/2-sdf.sha256"
diff -u "$work/1-urdf.sha256" "$work/2-urdf.sha256"
```

Models, bodies, joints and frames are emitted in name order within each
group. Attribute order follows each exporter’s fixed construction order.
The state JSON uses sorted local joint names. Vectors preserve component
order. Python's shortest round-trip float representation preserves precision.
Signed zero becomes positive zero. Omitted XML vectors retain the historical
`0 0 0` spelling. XML and JSON use UTF-8 with no timestamp or build directory.

## Replacement and recovery

The CLI finishes XML serialization and checks well-formedness before
writing. It serializes all state files, rejects output symlinks, directories
and attempts to overwrite the input, then stages bytes and copies of existing
files under a private `.kinforge-*` directory beside the outputs. Direct
Python exporters follow the same procedure for a single XML file.

A successful build replaces existing files. Each rename is atomic on a
filesystem supporting atomic replacement. The CLI installs sidecars first
and XML last. Readers can see a mixture of generations during this sequence.
Use separate output directories for concurrent builds.

If replacement fails, Kinforge restores previously replaced files in reverse
order and removes newly created files. If recovery itself fails, the error
names the retained `old/` directory. Stop other writers, restore the copies
by filename, then rebuild the whole set. After a process or machine crash,
check for leftover staging directories and rebuild before consuming output.
The workflow makes no crash-durability guarantee.

[Fault-injection tests](../tests/test_artifacts.py) cover serialization,
partial writes, failed replacements, rollback and recovery.
