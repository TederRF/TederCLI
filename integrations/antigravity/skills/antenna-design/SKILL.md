---
name: tedercli-antenna-design
description: >-
  Use this skill when designing, validating, simulating, tuning, or comparing
  planar antennas with TederCLI (antenna-cli) and Ansys HFSS via MCP. Enforces
  preflight checks and budget limits before launching HFSS to avoid wasted credits.
---

# TederCLI Agent-Safe Antenna Workflow

Always follow this order when calling `tedercli` MCP tools:

1. **Check environment first:** Call `doctor` to confirm the active HFSS profile (`ansys` or `student`) and running AEDT sessions.
2. **Choose & size without HFSS:** Call `recommend`, `explain`, or `synth` before creating a design.
3. **Create & preflight locally (zero credits):**
   - Call `design_new` (pass both `size_w_mm` and `size_h_mm`, or omit both).
   - Call `design_validate` and resolve every DRC or mesh-budget violation before solving.
4. **Submit with idempotency:** Call `sim_submit` with a deterministic `request_id` (and `state="on"`/`"off"` for reconfigurable designs).
5. **Poll conservatively:** Call `sim_status` / `task_status` using `poll_after_s` instead of tight loops.
6. **Report honest evidence:** Inspect `sim_results` and never claim a design passed, converged, or is fabrication-ready unless the solver returned real passing gates.
7. **Fabrication handoff:** Call `export_fab` only after a real passing HFSS verdict.
