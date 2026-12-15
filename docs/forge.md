# `kinforge forge`: a robot file from a mesh

`kinforge forge` writes a ready-to-use URDF (or SDF) for one rigid part, with a mass,
centre of mass and inertia worked out from the mesh. Start with a generated mesh:

```bash
kinforge forge --list-builtin
kinforge forge --builtin bracket --out bracket.urdf --density 2700
kinforge view bracket.urdf
```

and then your own:

```bash
kinforge forge part.stl --out part.urdf --units mm --density 7850
kinforge forge part.obj --out part.sdf --mass 0.4 --collision box
kinforge forge --builtin cube --out cube.urdf --mass 1 --view   # open it in 3D
```

## What you get

- `part.urdf` (or `.sdf`): one robot with one link. The mesh is the visual and, by default,
  the collision geometry. The `<inertial>` holds the mass, the centre of mass as its origin
  and the six inertia components about it.
- `meshes/part.stl`: a copy of your mesh next to the output, referenced as
  `meshes/part.stl`. The mesh is copied unchanged; an existing different file is only replaced
  with `--force`.
- The output is read back before the command succeeds: a URDF through Kinforge's own reader,
  an SDF by a structural parse and the model check (there is no SDF reader). The mesh must
  resolve inside the output folder to the bytes that were copied. Nothing is left behind if a
  check fails.

## Inputs

| Input | How it is read |
| --- | --- |
| `.stl`, binary or ASCII | the standard library only (a binary file is recognised by its size) |
| `.obj`, `.dae` | trimesh and pycollada, from `pip install "kinforge[mesh]"`; without them the command prints that line and exits with status 2 |
| `--builtin NAME` | `cube`, `cylinder`, `sphere`, `bracket`: meshes Kinforge generates in code, nothing third-party |
| `.json` | a Kinforge document, exported exactly as `kinforge build` does (`--format`, `--instance`, `--strict`) |

STL has no units, so give them with `--units m|mm` (default `m`), and `--scale` multiplies
on top. A DAE declares its own `<unit>`, which is applied to the mass properties (as
simulators do) and not repeated in the URDF `scale`. An OBJ's materials are ignored. Several
objects in one file are merged. Limits: 256 MiB and 2 million triangles.

## Mass properties

For a closed mesh the volume, centre of mass and inertia come from summing the signed
tetrahedra of its triangles. The mass is `--mass` (the density follows), or `--density` times
the volume.

With neither, **the mass is approximate**: a density of 1000 kg/m³ is assumed, KF115 warns, and
the output starts with an XML comment saying so. `--strict` turns forge warnings into errors.

| Mesh | Behaviour |
| --- | --- |
| closed, outward normals | exact integration |
| closed, inward normals | the sign is corrected, KF114 |
| open, non-manifold, zero volume | the bounding box stands in as a uniform box, KF113 |

`--collision box` writes the mesh's bounding box as the collision geometry, placed by a
geometry `origin` at its centre, with the mesh's own inertia.

## Options

`--out FILE` (required unless `--list-builtin`), `--format urdf|sdf` (default from the file name), `--name` (robot
and link name, default the file name), `--units`, `--scale`, `--mass`, `--density` (not both),
`--collision mesh|box`, `--force`, `--strict`, `--view` (URDF only), `--instance` (JSON input only), `--builtin`,
`--list-builtin`.

Mesh file names are made safe (`we ird.stl` becomes `we_ird.stl`); `meshes` may not be a
symbolic link. Exit status 1 means the input or output was invalid, 2 a usage error.
