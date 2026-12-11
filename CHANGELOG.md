# Changelog

All notable changes are documented here. Format: [Keep a Changelog](https://keepachangelog.com/),
versioning: [SemVer](https://semver.org/).

## [Unreleased]
### Added
- Three printed patch families on the existing planar/lumped-port HFSS pipeline (no engine
  changes needed): `patch-shorted` (quarter-wave shorted patch, grounded through a via wall),
  `patch-u-slot` (U-slot patch for a wider -10 dB band), and `patch-triangular` (equilateral
  triangular patch). Each ships with closed-form sizing (`synth.equations`), an `f0_model` for
  the fake-engine tuning loop, knowledge-base entries with sources, and golden/DRC tests.
- `patch-e-shaped` (E-shaped patch, same wideband-slot pipeline).
- Real-HFSS validation results for the new families (HFSS Student 2025 R2 through the CLI):
  `patch-rect` tunes to 2.471 GHz at -13.81 dB (56 MHz) in 4 iterations; `patch-shorted`
  passes in 1 iteration at -16.13 dB; `patch-u-slot` tunes to 2.45 GHz at -17.12 dB in
  6 iterations. `patch-triangular` and `patch-e-shaped` do not yet meet their spec within
  8 real HFSS iterations and are marked as unvalidated.
- `monopole-disc-uwb-notched` was removed after real HFSS showed no measurable 5.5 GHz
  notch (S11 stayed a smooth broadband response across 4.5-6.3 GHz).
- Far-field extraction in the HFSS engine is now robust across PyAEDT versions: CSV export
  fallback when the SolutionData API is absent, real phi/theta arrays from intrinsics, and
  gain/directivity ratio compared per angular sample (median) instead of independent
  maxima. Axial-ratio reading uses `get_expression_data` when available. Per-run projects
  are named `AntennaCLI_<run_id>.aedt`; native solver errors are classified as
  `AEDT_ENGINE_TERMINATED` instead of missing S11; an attached session's project is
  closed cleanly.
- Initial project: JSON CLI, MCP server, knowledge base, image tracing, analytic synthesis,
  recommender, design rule checks, HFSS Student mesh estimator, job queue and run store,
  fake and HFSS engines, tuning loop, analysis, plots and fabrication export.
- HFSS control hardened with techniques adapted from PyAEDT-MCP (Apache-2.0):
  process-isolated solves with real cancel and timeout, per-job AEDT ownership
  (`aedt_session.json`), psutil session discovery with Student detection,
  `release_on_exception=False`, `validate_simple` before solving, AEDT message-manager
  capture and error classification (`STUDENT_MESH_LIMIT`, `STUDENT_LICENSE`,
  `AEDT_CONNECTION_BROKEN`, `ONEDRIVE_LOCK`, ...), native Touchstone export, and
  `antenna hfss sessions|cleanup` (MCP: `hfss_sessions`, `hfss_cleanup`).

### Fixed
- Mesh statistics now read the total element count, not the largest solid.
- AEDT's `batch.log` is written to the job's run directory, not the caller's folder.
