# TederCLI Agent Guardrails

- Never run raw, unvalidated PyAEDT scripts when a `tedercli` MCP tool exists.
- Always run `design_validate` before `sim_submit`.
- Always pass a stable `request_id` on `sim_submit` so retries never duplicate HFSS solves.
- Never claim an antenna is converged, verified, or fabrication-ready without a passing real-HFSS verdict.
- Do not call `hfss_cleanup(confirm=true)` while a job is running.
