# Changelog

All notable changes are documented here. Format: [Keep a Changelog](https://keepachangelog.com/),
versioning: [SemVer](https://semver.org/).

## [Unreleased]

See [change status](docs/change-status.md) for the verified, pending and omitted scope.

### Changed
- Removed the F1 capability probe (`antenna hfss capabilities`) and the Optimetrics
  backends. The probe hung AEDT 2024 R1 on its first optimetrics check. `antenna sweep`
  now always uses one HFSS solve per variation; `yield` has no `--hfss-parametric` mode.
- SAR (`antenna sar`) and SBR+ (`antenna install`) are unavailable in this release. Their
  modules and tests were removed rather than shipping unverified solver paths.
- Real-HFSS integration tests run one test file per Python process through
  `scripts/run_hfss_suite.ps1`; AEDT 2024 R1 exhausted memory when one process launched
  AEDT repeatedly. The temporary coverage gate is 65%.

### Added
- Far-field metrics: directivity, gain, realized gain, radiation and total efficiency,
  front-to-back ratio and E/H-plane half-power beamwidths (IEEE 145 names), from the same
  HFSS far-field grid. Validation checks realized <= gain <= directivity.
- Q factor and Q-derived -10 dB bandwidth from the input impedance (Yaghjian-Best), added
  to every run's metrics.
- Design schema v2 additions: extra ports (lumped/wave/Floquet), lumped RLC and impedance
  elements with named states, and boundary recipes (radiation/PML/FE-BI, symmetry,
  lattice). v1 design files load unchanged.
- `antenna sweep --var acli_scale=...`, using one independent HFSS solve per variation.
- Wave ports, symmetry planes, PML/FE-BI boundaries and lumped elements in the HFSS model
  builder.
- `antenna import gerber` (exact for our own fab export, geometry for third-party folders)
  and `antenna export model --format step|sat`.
- `docs/hfss-capabilities-plan.md` and `docs/change-status.md`: the capability spec and the
  verified/pending/omitted implementation record.
- `slot-switched`: a microstrip slot with a series switch in the feed and named `on`/`off`
  states (`sim submit --state`), plus `mimo-patch-2` with two ports and the full S-matrix.
  Both await real-HFSS goldens.
- Finite-array builder (`antenna array build --grid 1x4`) with one port per element. Scan
  weighting is not implemented.
- The HFSS model builder now creates multiple ports, lumped RLC/impedance sheets, PML,
  FE-BI and symmetry boundaries, and writes results.sNp for multi-port runs.

### Removed (breaking)
- The `fake` engine and solver-selecting `--engine` options. Ansys HFSS is the only solver;
  every result is an HFSS solve. `antenna.yaml` `solver.engine` accepts only `hfss`. The
  `runs list --engine` filter remains for stored run metadata.
- `--allow-unsimulated` (`create`, `export fab`) and `--simulated-only` (`runs best`).
  Fabrication export refuses any run HFSS did not solve; `runs best` ranks HFSS runs only.
- Legacy families that did not pass a real-HFSS golden, and knowledge-base types and techniques
  the tool does not generate. See the family table in the README for what remains. The newer
  `slot-switched` and `mimo-patch-2` families are tracked as pending goldens.
- The `examples/plugin` sample family, which had no HFSS validation.
- Tests that mocked PyAEDT, replaced the HFSS runner or used the fake engine. Solver-free
  tests now use real HFSS 2024 R1 S11 curves recorded in `tests/data/hfss/`; everything
  that solves is in `tests/integration` and runs against real HFSS with `--run-hfss`.

### Fixed
- `image-slot` feed: the line now crosses the slot and ends in an open stub about
  lambda_g/4 past the slot's far edge, over ground (the microstrip-fed slot layout, as in
  the Ansys antenna toolkit). Before, the stub was measured from the slot centre and ended
  inside wide slots, so they could not be matched. The outline is turned so its long axis
  crosses the feed, and the ground is sized to the slot instead of the full size limit.
- Tuning no longer chases a sweep edge. When the sweep has no minimum at or below -6 dB
  away from its ends, one coarse wide scan (0.4-2.5 x target) locates the resonance and the
  tuner moves straight to it; with none, it stops with `NO_RESONANCE`.
- Job listing and claiming break ties on equal timestamps by insertion order.

### Added
- `image-slot` tunes `offset` (feed position along the slot) and `stub_w` (stub width,
  the wide tuning stub of wide-slot designs) in `antenna optimize`. Outlines under 3:1 are
  classed as wide slots and say so in the design notes.
- `tests/integration/test_hfss_pipeline.py`: submit, results, validate, manifest, report,
  plots, export, replay (cache), compare, fabrication, tune, yield, bench and optimize, all
  on real HFSS.
- Image families have goldens too, traced from `tests/golden/families/silhouette.png`.

### Added
- Full AEDT 2024 R1 or later is detected from the installer's `ANSYSEM_ROOT<vvv>` variables;
  the newest install wins. `ANTENNA_AEDT_VERSION=2025.2` picks one. Releases older than
  2024 R1 are refused (`AEDT_TOO_OLD`). `antenna doctor` lists every full install found.
- `docs/ansys-compatibility.md`: version matrix, the 2024 R1 gRPC launch note, and a study
  of the Ansys antenna toolkit and related Ansys repositories.
- `examples/ansys-toolkit/run_toolkit_model.py`: runs an Ansys Antenna Toolkit model on
  AEDT 2024 R1 with PyAEDT 1.9 (verified with `RectangularPatchProbe` and `PlanarInvertedF`).
- `scripts/smoke_install.py`: offline smoke test of a base install with no extras.
- CI: workflow security audit (zizmor), base-install smoke test on Windows, Linux and macOS,
  Python 3.14, docs build on pull requests, and a smoke test of the built wheel.
- `nightly` workflow: tests at the lowest allowed dependency versions and at the newest
  ones, including the newest PyAEDT 1.x.

### Changed
- Workflows start from `permissions: {}`, grant per-job least privilege, pin every action
  to a commit SHA, check out without persisted credentials, and set timeouts.
- Release: PyPI publishing runs in its own job in the `pypi` environment with only
  `id-token: write`. The tag must match the package version.
- `hfss-golden.yml` is now `hfss.yml`: it takes `aedt_version` and `profile` inputs, runs
  only from `main`, and runs one licensed solve at a time.
- Dependabot groups updates and waits 7 days before proposing a new release.
- `PYAEDT_USE_PRE_GRPC_ARGS` is set only when the user has not set it.

### Fixed
- Dependency floors raised to the first releases with Python 3.12 wheels:
  `shapely>=2.0.2`, `pyyaml>=6.0.1`, `psutil>=5.9.4`. The test suite passes at these floors.
- `psutil` is in the `dev` extra. Two process-safety tests failed without it on CI, which
  does not install the `hfss` extra.

## [0.1.0] - 2026-12-21

### Added
- Full Ansys Electronics Desktop support: an `ansys` solver profile auto-detected alongside
  Student. `antenna --profile student|ansys` and `ANTENNA_PROFILE` select one explicitly. The
  launcher passes `student_version=False` to a full install and uses up to 16 cores bounded by
  the machine.
- One AEDT desktop per tune session: `antenna tune` and `create` start it once, then attach
  each iteration, saving roughly 18 to 22 s per iteration. The desktop is stopped when the
  session ends, including on failure; a user session set through `ANTENNA_AEDT_PID` is reused
  but never stopped.
- Content-addressed solve cache under `runs/.solve_cache/`: identical designs return the
  stored result without starting HFSS. `--no-cache` / `ANTENNA_NO_CACHE=1` forces a fresh
  solve.
- `antenna tune` and `antenna create` print iteration, cache and desktop-reuse progress to
  stderr (stdout stays clean under `--json`).
- `lab` fabrication class: 1.0 mm minimum trace and gap for home/college etching and for the
  1 mm minimum-slot rule.
- Verdicts now include a `converged` check: a simulated run whose adaptive final delta-S is
  above 0.03 (0.01 for a fine run) fails. A solver that reports no delta-S is flagged as
  unverified in suggestions instead of failing.
- `ANTENNA_PYTHON` selects the Python (with PyAEDT) used for HFSS child processes, and a
  frozen `antenna.exe` built with `scripts/build-standalone.ps1`. A frozen build without that
  Python stops with `PYTHON_RUNTIME_MISSING` instead of an obscure error.

### Changed
- The solver profile used by doctor, design, mesh checks, tuning and the solve worker is
  resolved once from `ANTENNA_PROFILE`, then auto-detected (full Ansys first).
- Phase timings (launch, build, solve, export) are written to the run log.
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

### Changed
- Verdicts now include a `converged` check for simulated runs: a solve whose final adaptive
  delta-S exceeds 0.03 (0.01 for a fine run) fails, so an unconverged mesh can no longer be
  reported as a working antenna. A solver that reports no delta-S is flagged as unverified in the
  suggestions instead of failing.
- New `lab` fabrication class (`--fab-class lab`): 1.0 mm minimum trace and gap, for home or
  college-lab etching and for designs with a 1 mm minimum slot rule.
- `ANTENNA_PYTHON` selects the Python (with PyAEDT) that runs the HFSS child process. A frozen
  build without it stops with `PYTHON_RUNTIME_MISSING` instead of failing obscurely.
### Fixed
- The design-rule check flagged a trace or gap that was exactly the class minimum (a 1.000 mm slot
  failed a 1.0 mm rule) because of a floating-point boundary; exact-minimum features now pass.
- Mesh statistics now read the total element count, not the largest solid.
- AEDT's `batch.log` is written to the job's run directory, not the caller's folder.
