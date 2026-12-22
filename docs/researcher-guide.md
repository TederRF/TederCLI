# Researcher Guide

TederCLI (`antenna-cli`) is built for antenna researchers, faculty, and graduate students who need
**auditable, repeatable electromagnetic workflows** without turning simulation scripts into
one-off lab artifacts.

---

## 1. Zero-License Classroom & Exploration Workflow

Students and collaborators without an Ansys license can run the full pre-solve workflow on
Windows, Linux, or macOS:

```powershell
python -m pip install antenna-cli

# Generate a pre-solve demo bundle (no HFSS required)
antenna demo --out ./demo

# Study sizing equations, expected performance and HFSS recipe
antenna explain patch-rect --freq 2.45 --substrate fr4

# Compute closed-form starting dimensions
antenna synth --family patch-rect --freq 2.45 --substrate fr4

# Run DRC and mesh-budget preflight checks
antenna design validate ./demo/design.json
```

Pre-solve bundles are explicitly stamped `evidence_tier: "unverified"` and `simulated: false`.
Fabrication export refuses unsimulated runs.

---

## 2. Native Windows Workstation HFSS Execution (No VM Required)

TederCLI does **not** require a VM, Docker container, or cloud farm to run Ansys HFSS.
Run it directly on your **native licensed Windows workstation**:

1. Install the HFSS extra in a clean Python 3.12+ virtual environment:
   ```powershell
   python -m pip install -e ".[hfss,fab,plot,mcp,optimize]"
   ```
2. Verify your active AEDT installation:
   ```powershell
   $env:ANTENNA_PROFILE = "ansys"
   antenna doctor --json
   ```
3. Run a project pipeline or tuning loop locally:
   ```powershell
   antenna init --freq 2.45 --bandwidth 100 --size 60x60 --substrate fr4 --type patch-rect
   antenna run
   ```
4. For regression suites across multiple files, run `.\scripts\run_hfss_suite.ps1` directly on
   your native workstation (it runs one test file per Python process so Windows reclaims AEDT
   memory cleanly).

---

## 3. Reproducible Run Bundles for Papers & Peer Review

Every completed HFSS run writes a portable directory containing:

- `manifest.input.json` and `manifest.json` (SHA-256 artifact hashes, design hash, solver & tool versions, timing)
- `validation.json` (five evidence gates: `input`, `pre_solve`, `solve_quality`, `result`, `robustness`)
- `metrics.json`, `verdict.json`, `s11.csv`, `results.s1p`, `hfss_native.s1p`
- Solver diagnostics (`messages.json`, `validation.txt`)

Export a run bundle to attach to supplementary material, a thesis repository, or Zenodo:

```powershell
antenna runs list
antenna manifest <run-id>
antenna report <run-id> --out REPORT.md
antenna runs export <run-id> --out paper-artifacts/patch-2450
```

---

## 4. Sim-to-Real VNA Comparison

After fabricating a board and exporting a Touchstone `.s1p` file from your VNA:

```powershell
antenna compare --run <run-id> --measured board.s1p
```

The command interpolates the measured data onto the simulated frequency grid and reports:

- `f0_sim_ghz` and `f0_measured_ghz`
- `delta_f0_mhz`
- `rms_s11_error_db`

---

## 5. Safe AI-Assisted Research (MCP)

Connect TederCLI's MCP server to **Antigravity**, **VS Code**, **OpenCode**, or **Kiro** using
the templates in [AI & IDE integrations](integrations.md).

Built-in safety guardrails:

- `max_iter` and sweep variation counts are hard-capped at `50` per MCP call (`BUDGET_EXCEEDED`).
- `sim_submit` accepts `request_id` for idempotent retries and `state` for reconfigurable designs.
- Read-only evidence tools (`schema_dump`, `families_test`, `validate_design`, `validate_run`,
  `manifest_verify`, `compare_measured`, `report_run`) work directly over MCP.

---

## 6. Citing TederCLI

If you use TederCLI in published work, see `CITATION.cff` in the repository root:

```text
TederRF contributors. TederCLI (version 0.1.0): Evidence-first antenna design,
tuning and validation for Ansys HFSS, with a CLI and desktop studio.
https://github.com/TederRF/TederCLI (Apache-2.0)
```
