## Summary

<!-- Briefly describe what changed and why. -->

## Linked Issue

<!-- For example: Closes #123 or Refs #123 -->

## Checks Run

- [ ] `python -m pytest tests -q`
- [ ] `python -m mypy`
- [ ] `pre-commit run --all-files`
- [ ] `git diff --exit-code -- tests/golden` (or intentional golden changes explained below)

## Golden Diff / Fixture Changes

<!-- State "None" if tests/golden/ is unchanged. If any golden output changed, follow tests/fixtures/README.md and explain each changed value and its physical meaning. -->

## Unverified Items

<!-- Note anything not verified locally (for example, external simulators such as Gazebo or ROS). -->
