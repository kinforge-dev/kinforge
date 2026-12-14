These are the result files of **one** CI run, not a trend: the artifacts `conformance-sdf` and
`conformance-urdf` of run 49190826037 (2026-12-14, commit b394ac7 of pull request 170), as produced.
Tools: Gazebo `gz-sim8-cli` 8.16.0-1~noble with `libsdformat14` 14.9.0-1~noble, and
`liburdfdom-tools` 4.0.0-0ubuntu1 with Pinocchio 4.1.0.

Both consumers agree with `forward_kinematics` to at most 1.1e-16 m, so the error chart is empty
and the share-of-tolerance column carries no information yet. The Gazebo case is measured with
physics running and gravity off, at the instant its `measured` field states; see
`docs/conformance.md`. Replace the files only with the artifacts of a newer run.
