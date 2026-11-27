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
