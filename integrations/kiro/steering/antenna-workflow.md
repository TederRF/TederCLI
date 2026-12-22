# TederCLI (antenna-cli) Kiro Steering Rules

When designing or validating antennas in this workspace:

1. Run `doctor` first to confirm Python, packages, and the active HFSS profile.
2. Run `recommend` / `explain` / `synth` before generating geometry.
3. Run `design_validate` to verify DRC and mesh budget before calling `sim_submit`.
4. Pass a stable `request_id` to `sim_submit` so retries never duplicate HFSS solves.
5. Respect `poll_after_s` from `task_status` while waiting on long solves.
6. Report solver failures, non-convergence, and pending capabilities honestly. Never export fabrication files unless HFSS passed.
