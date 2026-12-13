# antenna-cli: industry-standard plan

Target: a professional HFSS-first command-line product for antenna design, simulation,
validation and fabrication handoff. This document is the target architecture and acceptance
plan. It distinguishes what exists today (0.1.0.dev0) from what must be built.

Companion documents: [roadmap.md](roadmap.md) for type coverage and real-HFSS status,
[antenna-types-reference.md](antenna-types-reference.md) for physics and references,
[hfss-student.md](hfss-student.md) for solver constraints, and
[exit-codes.md](exit-codes.md) for the current error contract.

## 1. Product definition

`antenna` is a local, scriptable engineering tool. A user states a requirement, selects or
accepts an antenna type, and receives a geometry, an HFSS simulation, a tuned result, a
validation report and fabrication files. It is designed for interactive use, CI pipelines,
and AI agents through the same stable contract.

The product is successful when:

1. A new user can go from a requirement to a first real HFSS result without reading source
   code or knowing PyAEDT.
2. A result says exactly which checks passed, which did not run, and what evidence supports
   it. A failed or unconverged solve is never presented as a working antenna.
3. Every result can be reproduced from a small project file and an immutable run manifest.
4. Automation can rely on stable commands, JSON Schemas, exit codes, idempotent operations,
   timeouts, cancellation, and deprecation policies.
5. A design that works in the fake engine is not automatically accepted: each shipped type
   has real-HFSS evidence at the stated solver version.

### Non-goals

- Not a general CAD replacement. Geometry is antenna-specific and parametric.
- Not a second full-wave solver. HFSS is the reference engine; the fake engine is only for
  tests and demos and is labelled `simulated: false` everywhere.
- Not an automatic certification tool. It supplies simulation evidence; EMC, safety,
  medical and regulatory certification still require appropriate review.
- Not a cloud service by default. No design, log or telemetry leaves the machine without an
  explicit command.

## 2. Where the product stands

Working today:

- Click CLI with `--json`, MCP server, doctor, knowledge base, recommender, image tracing,
  analytic synthesis, design/DRC, job queue, run store, fake and HFSS engines, 2-knob tuning,
  plots, Gerber/DXF export, session cleanup, stable exit codes 0 to 7.
- 15 original geometry families plus the new patch families. All are built through one
  planar/lumped-port HFSS path; no engine work is needed per planar family.
- Real HFSS Student validation: `patch-rect`, `patch-shorted` (after the inset fix), and
  `patch-u-slot` reach their 2.45 GHz spec. `patch-triangular` and `patch-e-shaped` do not
  yet meet their specs. The non-functional notched UWB disc was removed.

Gaps to close, in order:

1. **Trust:** no convergence gate, no physics sanity checks, no `antenna validate`, no run
   manifest, no simulated-vs-measured comparison, no tolerance study.
2. **Reliability evidence:** the real-HFSS regression suite is one integration test, not a
   per-family golden suite. Three real defects escaped 228 unit tests.
3. **Optimization:** only `scale` and `match`. Complex shapes need more parameters and an
   optimizer, not better hand-derived guesses.
4. **Product surface:** no project file, no guided `init`, no stage caching, no `run`/`watch`,
   no documented plugin SDK, no release automation or package on PyPI.
5. **Scope:** no 3D/wire families, arrays, MIMO, pixel design, or MIMO metrics. These come
   after the trust and reliability layers, not before.

## 3. Architecture

### 3.1 Layered architecture

The CLI and MCP server are adapters over one application layer. No simulation or validation
logic may live in a Click command or an MCP handler.

```
+-------------------- interface adapters --------------------+
| CLI (Click)         MCP server (stdio)        Python API    |
| human renderer      JSON-Schema tools        typed service  |
+---------------------------+--------------------------------+
                            | same request/response models
+---------------------------v--------------------------------+
| Application services (use cases)                           |
| init, recommend, synthesize, validate, optimize, compare,  |
| export, report, run_pipeline, replay, cleanup              |
+---------------------------+--------------------------------+
                            |
+---------------------------v--------------------------------+
| Domain (pure Python, no AEDT imports)                      |
| Spec, Design, Geometry IR, TypePack, KB, DRC, synthesis,   |
| Metrics, Validation gates, Optimizer policy, Manifest      |
+---------------------------+--------------------------------+
                            | ports (Protocols / ABCs)
+-----------+---------------+---------------+----------------+
| EnginePort| RunStorePort  | ArtifactPort  | Clock/Process  |
+-----+-----+-------+-------+-------+-------+-------+--------+
      |             |               |               |
+-----v-----+ +-----v------+ +------v------+ +------v-------+
| HfssEngine| | SQLite store| | filesystem | | subprocess   |
| FakeEngine| | migrations  | | content hash| | psutil jobs  |
+-----------+ +------------+ +-------------+ +--------------+
      |
  child runner process -> PyAEDT -> AEDT/HFSS Student
```

Dependency rule: domain code imports nothing from `cli`, `mcp_server`, `service` or
`engine.hfss`. It can be imported, tested and reused without PyAEDT installed.

### 3.2 Current-to-target module map

| Current | Target | Change |
|---|---|---|
| `cli.py`, `mcp_server.py` | `interfaces/cli.py`, `interfaces/mcp.py` | Thin adapters, shared command metadata, output envelopes |
| `service.py` | `app/services/*.py` | One module per use case, explicit request/response models |
| `schemas/models.py` | `domain/models.py` | Versioned domain models plus JSON Schema snapshots |
| `design.py`, `drc.py`, `synth/` | `domain/design.py`, `domain/drc.py`, `domain/synthesis/` | Pure domain |
| `families/*.py` | `families/<type>/` type packs | One package per type with all six required parts |
| `kb/data/*.yaml` | `kb/data/*.yaml` + schema validation | Numeric expected ranges, source and verification flags |
| `engine/base.py` | `domain/ports.py` | Protocols for engine, store, artifacts and processes |
| `engine/hfss.py` (about 700 lines) | `engine/hfss/{session,builder,setup,export,errors,supervisor}.py` | Split by responsibility; no behaviour change in the first refactor |
| `tune/loop.py` | `optimize/{policy,optuna_backend,multi_fidelity}.py` | N-parameter optimizers behind one interface |
| `store/db.py` | `store/sqlite.py` + migrations | Versioned migrations, no silent schema edits |
| new | `validate/gates.py`, `validate/report.py` | Gates 0 to 4 and the evidence model |
| new | `manifest.py` | Run provenance and artifact hashes |

### 3.3 Type pack contract

An antenna type is supported only when all six parts exist and pass:

1. **Knowledge:** principle, equations, expected numeric ranges (bandwidth, gain,
   efficiency, size), polarisation, pattern, source, and `verified: true|false`.
2. **Synthesis:** closed-form starting dimensions from spec and substrate.
3. **Geometry:** deterministic builder returning a `Design` (Geometry IR), with named
   parameters and bounds for the optimizer.
4. **Simulation recipe:** excitation, boundary, air-box rule, symmetry, solution frequency,
   sweep, mesh seeds, far-field setup, Student feasibility, and reduction strategy.
5. **Validation rubric:** required metrics and acceptance checks, including expected ranges.
6. **Evidence:** unit tests, fake-engine golden, and a real-HFSS golden run recorded on a
   named AEDT version. A type without the last item is marked `unvalidated`, not "supported".

### 3.4 Data contracts

`Spec` (input), `Design` (geometry), `Metrics`, `Verdict` and `Job` keep their current role.
The following are added.

**Run manifest** (`manifest.json`, immutable, written before the first solve):

```json
{
  "schema_version": "2",
  "run_id": "20261211-105912-13c275",
  "tool": {"name": "antenna-cli", "version": "1.0.0", "git_commit": "..."},
  "created_utc": "2026-12-11T10:59:12Z",
  "request": {"command": "tune", "argv": ["--family", "patch-rect", "--freq", "2.45"]},
  "spec_hash": "sha256:...",
  "design_hash": "sha256:...",
  "family": "patch-rect",
  "engine": {
    "name": "hfss",
    "aedt_version": "2025.2",
    "pyaedt_version": "1.9.0",
    "profile": "student",
    "flags": {"student_version": true, "remove_lock": true, "grpc_secure_mode": false}
  },
  "materials": [{"id": "fr4", "er": 4.4, "tand": 0.02, "h_mm": 1.524, "source": "kb"}],
  "mesh": {"estimated": 23562, "actual": 11226, "adaptive_passes": 11,
           "delta_s": 0.00413, "delta_s_target": 0.01},
  "artifacts": [{"path": "results.s1p", "sha256": "...", "bytes": 18312}],
  "timing": {"queued_s": 0.1, "solve_s": 75.3},
  "validation": {"report": "validation.json", "status": "pass"}
}
```

**Validation report** (`validation.json`):

```json
{
  "schema_version": "2",
  "run_id": "...",
  "overall": "pass",
  "gates": [
    {"id": "input", "status": "pass", "checks": []},
    {"id": "pre_solve", "status": "pass", "checks": [
      {"id": "drc", "status": "pass", "measured": 0, "expected": 0},
      {"id": "mesh_budget", "status": "pass", "measured": 23562, "expected": "<= 64000"}
    ]},
    {"id": "solve_quality", "status": "pass", "checks": [
      {"id": "convergence", "status": "pass", "measured": 0.00413, "expected": "<= 0.01"},
      {"id": "energy_sanity", "status": "pass", "measured": {"efficiency": 0.49}}
    ]},
    {"id": "result", "status": "pass", "checks": [
      {"id": "f0", "status": "pass", "measured_ghz": 2.471, "target_ghz": 2.45},
      {"id": "s11_at_target", "status": "pass", "measured_db": -13.81, "limit_db": -10}
    ]},
    {"id": "robustness", "status": "not_run", "checks": []}
  ],
  "warnings": []
}
```

Statuses are `pass`, `fail`, `warn`, `not_run`, `skipped`. `not_run` is never silently
converted to `pass`: the overall result is `pass` only when all required gates are `pass`.
A `warn` result states why (for example, a mesh cap stopped refinement) and can still be
used if policy allows.

**CLI JSON envelope (v2).** Keep the existing top-level style for compatibility and add
metadata; do not break the current `--json` consumers:

```json
{"ok": true, "schema_version": "2", "request_id": "...", "duration_ms": 75300,
 "data": {"...": "..."}, "warnings": [], "artifacts": ["..."]}
```

Errors use the existing shape: `ok: false`, `error.message`, `error.exit_code`,
`error.subcode`, `error.details`. Human output is the default; `--json` is single-line JSON
for machines. `--json` output is stable and covered by JSON Schema snapshots in CI.

## 4. CLI surface

### 4.1 Global contract

```
antenna [--json] [--home PATH] [--quiet] [--verbose] [--no-color] [--yes] COMMAND
```

- Human output: concise tables, aligned values, explicit units, a final PASS/FAIL line,
  and the next command to run. Color is optional and never the only carrier of meaning.
- `--json`: exactly one JSON object on stdout. Logs go to stderr (or the job log), never
  into the JSON.
- Interactive prompts are used only when input is missing and stdin is a TTY. `--yes`
  accepts defaults; non-interactive runs never block on a prompt.
- Every long operation supports `--timeout`. `sim cancel`, `tune`, `create` and `run`
  support real cancellation.
- `--dry-run` prints planned operations and estimated mesh without launching AEDT.
- `--version` prints tool, schema, Python and (if present) PyAEDT/AEDT versions.
- Paths are resolved against the current project. Traversal outside `--home` or the
  explicitly selected project is rejected (`PATH_ESCAPE`).

### 4.2 Command tree

Commands marked `new` are target additions. Everything else exists in some form today and
keeps its current meaning.

| Command | Purpose |
|---|---|
| `antenna init` (new) | Guided project setup; writes `antenna.yaml` and validates it |
| `antenna doctor` | Read-only environment, license, package, port, lock and session checks |
| `antenna kb list|show` | Cited antenna types, feeds, substrates and techniques |
| `antenna recommend` | Ranked type/feed/substrate with reasons, rejections and expected ranges |
| `antenna synth` | Closed-form starting dimensions; no simulation |
| `antenna design new|validate|show|preview` | Create geometry, run pre-solve checks, inspect |
| `antenna validate` (new) | All validation gates on a design and/or completed run, one report |
| `antenna bench` (new) | Reference designs against analytic, fake or HFSS goldens |
| `antenna run` (new) | Execute the cached project pipeline: recommend -> synth -> design -> validate -> sim -> tune -> validate -> report |
| `antenna watch` (new) | Re-run DRC, mesh estimate and preview on project file save; never solves without `--solve` |
| `antenna sim submit|status|logs|cancel|results` | Job lifecycle; `--wait`, `--farfield`, `--timeout` |
| `antenna tune` | Multi-parameter, multi-objective optimization with a budget and honest verdict |
| `antenna pixel` (new, later) | Binary pixel design region with connectivity/DRC filtering |
| `antenna runs list|show|best|compare|replay|export` | History, comparison, reproduction from manifest |
| `antenna analyze metrics|plot` | Metrics, S11, Smith chart, 2D/3D patterns |
| `antenna compare` (new) | Run vs run, coarse vs fine, simulated vs measured `.s1p`/`.s2p` |
| `antenna export fab` | Gerber X2, drill, outline, DXF, BOM and fabrication notes |
| `antenna report` (new) | Standalone HTML/PDF/Markdown report from a run manifest (PDF optional) |
| `antenna hfss sessions|cleanup` | Session inspection and safe cleanup of owned sessions |
| `antenna mcp` | MCP server with the same commands and contracts |
| `antenna worker --once` | Internal/explicit job worker |
| `antenna schema` | Current JSON Schemas for Spec, Design, Metrics, Verdict, Manifest, ValidationReport |

`design validate` remains the pre-solve DRC command. `validate` is the full evidence report.
This avoids overloading one word with two meanings.

### 4.3 Exit codes

Keep the existing contract in [exit-codes.md](exit-codes.md). It is already suitable for
CI and agent branching:

| Code | Meaning | New usage |
|---|---|---|
| 0 | OK | Includes `warn` results allowed by policy; warnings are in the payload |
| 2 | INVALID_INPUT | Bad flags, project file, schema or infeasible spec |
| 3 | DRC_VIOLATION | Any fabrication or geometry rule violation |
| 4 | SOLVER_ERROR | AEDT launch/session/setup/solve failures, mesh cap, artifact export failure |
| 5 | NOT_FOUND | Unknown run, job, family, type, substrate, artifact |
| 6 | BUSY_OR_CANCELLED | Job running, lock held, timeout, user cancellation |
| 7 | SPEC_NOT_MET | Valid simulation completed but acceptance criteria failed |

Do not use exit 1 for ordinary CLI failures; reserve it for unexpected internal errors and
always include a request id and a redacted diagnostic bundle. Add new sub-codes rather than
changing the meaning of a code. Click usage errors remain 2 for compatibility.

### 4.4 Project file

`antenna init` writes `antenna.yaml`, which is the only file a user needs to check into
source control. Secrets and absolute machine-specific paths are not written.

```yaml
schema_version: "2"
project: wifi_2450
spec:
  freq_ghz: 2.45
  bandwidth_mhz: 100
  size_mm: [40, 40]
  polarization: linear
  s11_max_db: -10
  gain_min_dbi: 2
  f0_tol_pct: 1.0
  fab_class: standard
  substrate: fr4
selection:
  type: auto        # or patch-rect, monopole-printed, ...
  family: auto
  allow_unvalidated: false
solver:
  engine: hfss
  profile: student
  adaptive: true
  farfield: true
  max_parallel_jobs: 1
  timeout_s: 1800
optimization:
  enabled: true
  backend: auto     # optuna (TPE/CMA-ES/NSGA-II) when installed
  max_evaluations: 25
  wall_time_s: 3600
  objectives: [s11_over_band, gain]
validation:
  convergence:
    max_delta_s: 0.01
    min_consecutive_passes: 2
  tolerance:
    enabled: false
    samples: 40
  require_gain_efficiency_checks: true
fabrication:
  profile: jlcpcb_2layer_1oz
  export_on_pass: true
artifacts:
  directory: runs
```

Precedence, low to high: built-in defaults < `antenna.yaml` < named profile < command flags
< environment overrides for CI. The effective configuration is stored in the run manifest.

## 5. Execution model

### 5.1 Pipeline stages and caching

`antenna run` executes a dependency graph, not a hardcoded script:

```
config -> recommend -> synth -> design -> pre_solve_validate
  -> simulate -> metrics -> result_validate
  -> [optimize -> simulate -> ...]
  -> fine_verify -> report -> fab_export (optional)
```

- Each stage has an input hash: effective config, upstream design hash, family code version,
  KB version, and engine/profile. The cache key includes all of them.
- A cache hit reuses artifacts only if the manifest and artifact hashes verify.
- Changing `gain_min_dbi` reruns validation, not HFSS. Changing `scale` reruns geometry,
  DRC, mesh estimate and simulation, but not KB loading or recommendation.
- A failed stage stops downstream stages and returns the relevant exit code. `run --resume`
  continues from the first uncached failure.
- `antenna replay <run_id>` reproduces from the manifest into a new run directory, never
  overwriting the original.

### 5.2 Jobs and sessions

The current design (worker process, SQLite store, child HFSS runner, per-job run directory,
per-job `aedt_session.json`, cancel and timeout) is the right foundation. Industry-grade
behaviour requires:

- Atomic job state transitions (`queued -> running -> done|failed|cancelled`), persisted
  before the action they describe.
- A worker lock plus per-project writer lock. One writer per AEDT project, always.
- Idempotent submission via `--request-id`: the same request id returns the existing job
  instead of starting a duplicate solve.
- Cancellation: stop the worker child, then the AEDT session it owns; never kill an AEDT
  process the tool did not start.
- Startup recovery: jobs stuck in `running` are marked failed with `INTERRUPTED` and a
  diagnostic tail; an orphan session is reported, not silently adopted.
- Log streaming with a cursor, so `sim logs --follow` reconnects without duplicates.
- No retry of a deterministic solver failure. Retry only transient launch/connection errors,
  with bounded backoff and the same request id.
- Student limits enforced before launch: 64k volume elements, about 8k surface elements,
  four cores, one solve at a time. `ANTENNA_MAX_PARALLEL_HFSS` can lower, never raise, the
  safe default.

### 5.3 HFSS engine internals

Split the current module along these boundaries without changing its public `Engine` API:

| Module | Responsibility |
|---|---|
| `engine/hfss/session.py` | Process discovery, ownership, launch flags, `ANTENNA_AEDT_PID` attach, release/close |
| `engine/hfss/builder.py` | Design IR -> AEDT geometry, vias, ports, materials, air box, symmetry |
| `engine/hfss/setup.py` | Solution setup, adaptive passes, sweep, far-field/infinite sphere |
| `engine/hfss/export.py` | Touchstone, S11 CSV, far-field grids, axial ratio, mesh stats, messages |
| `engine/hfss/errors.py` | Message-manager parsing, error signatures, sub-code classification |
| `engine/hfss/supervisor.py` | Child process, timeout, cancellation, log forwarding, result collection |

The builder is a recipe per type, not one hardcoded planar function. This is what unlocks
3D and aperture types later: a recipe can request wave ports, coax feeds, 3D primitives,
PML, symmetry planes and Floquet boundaries without touching the supervisor.

HFSS setup defaults must be explicit and reportable:

- Adapt at the highest frequency of interest; for wideband use multi-frequency adaptation
  when the mesh budget allows.
- `MaxDeltaS <= 0.01` for final verification, minimum converged passes 2, cap passes by
  the Student budget. Record the actual delta S per pass.
- Radiation boundary at least lambda/4 at the lowest frequency, or FE-BI when available.
  The report says which and why.
- 2D sheet conductors by default, real thickness for final verification, finite
  conductivity copper. Feed and reference must match the type's recipe.
- No symmetry for CP, asymmetric feeds, or when cross-polarization is reported.
- If the mesh cap is reached before the convergence target, the run is `warn` with
  `STUDENT_MESH_LIMIT`, never a silent pass.

## 6. Validation and evidence

This is the highest-priority new capability. It implements the roadmap's four gates as code.

| Gate | Checks | Failure behaviour |
|---|---|---|
| 0. Input | Schema, unit consistency, frequency range, stock substrate, connector/feed compatibility, type is verified or explicitly allowed | Exit 2, no AEDT launch |
| 1. Pre-solve | DRC against the selected fab profile, board containment, port contact, via rules, mesh estimate within profile, closed-form sizing sanity | Exit 3 or 4, no solve |
| 2. Solve quality | Adaptive convergence (`delta_s`, passes), energy sanity (`|S|<=1`, efficiency bounds, `realized_gain <= directivity`), boundary/port checks, native AEDT warnings | Exit 4 if unusable, `warn` if capped |
| 3. Result | S11/bandwidth/f0, gain, efficiency, axial ratio, expected range per type, spurious resonances | Exit 7 if the spec is not met |
| 4. Robustness | Fine-mesh repeat, tolerance/yield (optional), measured data comparison (optional), manifest completeness | Exit 7 or `warn` per policy |

Rules:

- Every check has an id, measured value, expected value, units, source (KB entry or spec),
  and evidence artifact. No check is a bare boolean.
- `gain_min_dbi` requires far-field data. `tune` must either request far-field on the
  candidate that is about to be judged, or mark the gain check `not_run` and keep the
  overall result from claiming `pass`.
- Physics sanity examples: radiation efficiency in [0, 1], realized gain not exceeding
  directivity, peak directivity finite and positive, no NaN/Inf in exported arrays,
  frequency grid strictly increasing, S11 magnitude finite and passive at every point.
- Type-range examples: a rectangular patch claiming 12 dBi gain is a `physics_outlier`
  warning with likely causes (wrong normalization, missing dielectric loss, bad port
  reference, unconverged mesh), not an automatic rejection.
- The report always distinguishes simulated, measured, analytic and not-run evidence.
  `engine: fake` can never produce a `simulated: true` result.

Real-HFSS evidence policy:

- Every supported family stores a golden summary under `tests/golden/<family>/`: design
  hash, AEDT/PyAEDT version, mesh, delta S, f0, S11 band, gain, efficiency, tolerances.
  The huge solver project is not committed.
- The self-hosted HFSS test lane runs these goldens on release candidates and on a schedule.
  A tolerance is allowed for solver-version differences; a deliberate solver upgrade gets
  its own baseline review.

## 7. Extensibility

### 7.1 Family plugin SDK

A third-party type is a Python package exposing a `Family` entry point. The SDK adds:

- `antenna_cli.sdk` with the stable `TypePack` API and helper functions (ports, air box,
  symmetry, DRC, mesh estimate, reports).
- `api_version` in the plugin manifest. The host refuses an incompatible major version
  with a clear error; minor versions are backward compatible.
- `antenna families test <id>` runs the pack's self-checks and prints exactly which of the
  six parts is missing.
- Plugins are installed explicitly with `pip install`. The CLI never downloads or imports a
  plugin from a URL, and shows the plugin name/version in the run manifest.
- Example packs: `antenna-family-square-loop` (already exists), plus one CP type and one
  wave-port type. Examples are tests of the SDK, not dead documentation.

### 7.2 Knowledge base

- YAML remains human-editable and cited. JSON Schema validation runs in CI.
- Each numeric range has `min`, `max`, `typical`, `unit`, `source` and `verified`. The
  current qualitative `narrow/medium/wide` classes stay as a display convenience.
- A substrate with `verified: false` is never recommended by default and never silently
  treated as fabrication-ready.
- `antenna kb show <id>` prints the formula, range, source and which types use it.

## 8. Quality, security and compliance

### 8.1 Test pyramid and CI

| Layer | What runs | Where |
|---|---|---|
| Unit | Domain, equations, DRC, mesh, schemas, KB validation, error classification | Every push, 3 OS x Python 3.12/3.13 |
| Contract | JSON Schema snapshots, CLI help, MCP tool schemas, exit-code table | Every push |
| Property/fuzz | DRC invariants, polygon validity, JSON and project-file fuzz, SVG sanitization, path traversal | Every push |
| Golden (fake) | Every family's deterministic geometry/metrics | Every push |
| Integration | HFSS real solves, one smoke plus per-family goldens | Self-hosted Windows HFSS runner, PR label + nightly |
| Packaging | Wheel/sdist, pip install, `antenna doctor`, smoke script | Every release candidate |
| Compatibility | Named PyAEDT minors and AEDT 2025 R2 baseline; future versions explicitly added | Scheduled |

Coverage stays at or above 85 % as a floor; new validation code targets 95 %. Coverage is a
regression signal, not the goal: real-HFSS goldens are the correctness evidence.

### 8.2 Security

- No `shell=True` for project-derived values. Commands use argument arrays; paths are
  resolved and confined before use.
- SVG parsing stays restricted: no external entities, no scripts, no external references,
  size and path-count limits, `SVG_UNSAFE`/`SVG_MALFORMED` errors.
- Project files and plugin metadata are untrusted input. Validate before use; never eval
  values. YAML uses a safe loader.
- No telemetry by default. If added, it is opt-in, documented field-by-field, and disabled
  in CI.
- Logs redact environment variables and credentials, and never include full `.aedt` project
  contents.
- Dependency pinning for releases, vulnerability scanning in CI, SBOM (CycloneDX), signed
  wheels and sdist via trusted publishing, and a SECURITY.md response process.
- GPL engines are never bundled into the Apache-2.0 wheel. If an open solver is added later,
  it is an optional subprocess plugin with its own license review.

### 8.3 Reliability and performance targets

| Operation | Target |
|---|---|
| `antenna --help`, `--version` | under 1 s on a typical laptop |
| `antenna doctor` (no solves) | under 5 s, never starts/stops a process |
| `design new` fake engine | under 2 s for a normal planar design |
| Job submission to queued response | under 300 ms, excluding AEDT launch |
| Log follow latency | under 2 s |
| Ctrl-C / `sim cancel` | worker stopped, owned AEDT session stopped, state persisted |
| Crash recovery | next command reconciles running jobs and owned sessions deterministically |

### 8.4 Versioning and compatibility

- SemVer for the package and for each public schema. Additive fields keep the major
  version; removals or meaning changes require a new major and a migration guide.
- CLI commands are deprecated for at least one minor release, with a warning in human
  output and a `deprecated` field in JSON. Removed only in the next major.
- PyAEDT and AEDT versions are part of the run manifest. A new PyAEDT minor is a tested
  compatibility change, not an automatic dependency bump.
- Run store migrations are ordered and tested from every prior released schema.

## 9. Documentation and support

Use the Diataxis structure, generated from the CLI where possible:

1. **Tutorials:** `2.45 GHz patch from zero`, `image to antenna`, `tune a custom family`.
2. **How-to:** fix `STUDENT_MESH_LIMIT`, attach to an AEDT session, compare a measured
   `.s1p`, add a substrate, write a family plugin, run HFSS in CI.
3. **Reference:** every command, every JSON Schema, every exit code/sub-code, every
   validation check, every KB entry with citation.
4. **Explanation:** how each antenna family works, why the simulation recipe is correct,
  how tuning and validation make a result trustworthy.

Also ship:

- A troubleshooting page keyed by sub-code with the exact next command to run.
- An example gallery with real HFSS numbers, including failures and their causes.
- An API reference generated from type hints and docstrings.
- A support matrix: OS, Python, AEDT, PyAEDT, HFSS edition, known limits.
- An upgrade guide per minor release and a public CHANGELOG.

## 10. Delivery roadmap

Each phase has an exit gate. Do not start the next phase's feature work before the gate is
met; small bug fixes can proceed in parallel.

### Phase A: Trust and reproducibility (highest priority)

Deliver: validation gates 0 to 3, `antenna validate`, convergence enforcement, physics
sanity checks, run manifest with artifact hashes, `antenna schema`, JSON contract tests.

Exit gate:

- A deliberately unconverged run cannot produce `pass`.
- A fake-engine run can never produce `simulated: true`.
- A real patch result reproduces from its manifest and verifies artifact hashes.
- `gain_min_dbi` is either evaluated with far-field data or reported `not_run`.

### Phase B: Real-HFSS regression and failing families

Deliver: opt-in per-family real-HFSS suite (`--run-hfss`), golden summaries, CI workflow
documentation for a self-hosted Windows runner, `runs` cleanup, release-safe fixtures.

Exit gate:

- `patch-rect`, `patch-shorted`, `patch-u-slot` meet their real-HFSS goldens within stated
  tolerances. `patch-triangular` and `patch-e-shaped` are fixed and pass, or are removed
  from the supported catalogue. A failing type is not left as an unlabelled landmine.

### Phase C: Optimizer and type-pack SDK

Deliver: `Optimizer` interface with Optuna backend (TPE/CMA-ES/NSGA-II), N-parameter bounds
from type packs, multi-fidelity screening, budget/patience, run-store warm start. Extract
the type-pack SDK and split the HFSS engine modules.

Exit gate:

- A 5-parameter problem improves over the 2-knob baseline on a fixed real-HFSS budget.
- An example third-party family passes `families test` without importing `antenna_cli`
  internals.
- Engine split has no behaviour change in the real-HFSS suite.

### Phase D: Guided product workflow

Deliver: `antenna.yaml`, `init`, `run` with stage cache, `watch` (DRC/preview only by
default), `replay`, `compare`, `report`, `runs export`, idempotent `--request-id`.

Exit gate:

- A fresh directory reaches a validated result with `antenna init && antenna run`.
- Changing a validation threshold reuses the cached solve.
- Two concurrent submissions with the same request id produce one job.
- A second machine can reproduce the design from the project file plus manifest (same
  solver environment), with matching artifact hashes for deterministic stages.

### Phase E: Release engineering and 1.0

Deliver: PyPI trusted publishing, signed artifacts, SBOM, docs site, support matrix,
migration guide, performance targets, security review, `pipx` install path.

Exit gate:

- `pipx install "antenna-cli[hfss]"` works on a clean Windows machine with HFSS Student.
- Fresh-install tutorial completes using only documentation.
- All public JSON Schemas, exit codes and deprecation notes are versioned.
- Release candidate passes the full public CI and the self-hosted real-HFSS lane.

### Phase F: New capability, only after 1.0

Deliver in separate minor releases: T1/T2 type packs, then wave-port/3D types, arrays and
MIMO metrics, pixel design, tolerance/yield and measured-data comparison. Each type or
feature ships with its own validation rubric and real-HFSS evidence.

## 11. Final user experience

This is the target interaction, not a claim that all commands exist today.

```console
$ antenna init
? Target frequency: 2.45 GHz
? Required bandwidth: 100 MHz
? Board limit: 40 x 40 mm
? Substrate: fr4 (verified)
? Polarization: linear
? Minimum gain: 2 dBi
Wrote antenna.yaml

$ antenna run
[recommend]  patch-rect, patch-u-slot, patch-shorted (3 candidates)
[design]     patch-rect 46.4 x 42.2 mm exceeds 40 x 40 mm -> rejected
[design]     selected patch-shorted, 46.4 x 27.7 mm
[validate]   DRC pass; mesh 19,633 / 64,000; quarter-wave sizing pass
[hfss]       queued job 20261211-... (Student, 4 cores)
[hfss]       adaptive pass 8, delta S 0.0057, 18,659 tets
[result]     f0 2.450 GHz, S11 -16.13 dB, band 2.429-2.471 GHz (42 MHz)
[farfield]   gain 2.6 dBi, efficiency 0.48, axial ratio 51 dB (linear)
[validate]   gates: input pass, pre-solve pass, solve-quality pass, result pass,
             robustness not_run (enable validation.tolerance for yield)
PASS  run 20261211-...  report: runs/.../report.html

$ antenna compare --measured board.s1p --run 20261211-...
delta f0: +18 MHz (+0.7 %), delta bandwidth: -5 MHz, RMS S11 error: 1.8 dB

$ antenna export fab --run 20261211-... --out fab/
wrote F_Cu.gbr, B_Cu.gbr, board.gbr, drill.drl, fab-notes.md
```

Failure behaviour is equally important:

```console
$ antenna run
[validate] FAIL: convergence
  measured: delta S 0.0650 after 10 passes (23,955 estimated tets)
  required: <= 0.01 for 2 consecutive passes
  likely:   Student mesh cap or coarse setup
  next:     antenna design validate design.json
            antenna hfss sessions
exit 4 (SOLVER_ERROR / STUDENT_MESH_LIMIT)
```

An agent sees the same information as JSON and can branch on `SOLVER_ERROR`,
`STUDENT_MESH_LIMIT`, `SPEC_NOT_MET` or `DRC_VIOLATION` without parsing prose.

## 12. What is needed to execute this plan

From the maintainer/team:

1. A GitHub remote, branch protection, issue/PR templates, release ownership and a
   decision on package name availability on PyPI.
2. Access to the HFSS Student Windows machine for scheduled golden runs, a naming
   convention for run storage, and a policy for keeping a small set of golden `.aedt`
   reference projects outside git.
3. Verified substrate datasheets and at least one fabricated/measured board for a
   simulation-vs-measurement reference. Without this, Gate 4 remains simulation-only.
4. A code-signing/PyPI trusted-publishing identity and a decision on telemetry (default:
   none) and support channels.
5. Product decisions: which families must be supported at 1.0, what the acceptance
   tolerance is per family, and whether `warn` results are allowed in fabrication export.

From the codebase:

- The layering refactor in section 3, without changing behaviour in one large rewrite.
- Validation and manifest code first; new antenna types second; pixel/3D/array work last.
- Every new claim backed by an artifact: a test, a golden run, a cited KB entry, or a
  documented limitation.

## 13. Definition of "industry standard" for a 1.0 release

- [ ] One command from a clean project to a validated real-HFSS result.
- [ ] Stable, documented CLI and JSON Schemas, exit codes, deprecation policy, SemVer.
- [ ] Every supported family has unit, fake, and real-HFSS golden evidence.
- [ ] No unconverged, fake, or physically inconsistent result can be reported as passing.
- [ ] Run manifest makes a result reproducible and artifacts tamper-evident.
- [ ] Cancellation, timeout, crash recovery, idempotent submit and session ownership
      tested.
- [ ] Signed wheel and sdist on PyPI, SBOM, pinned dependencies, security policy tested.
- [ ] Documentation covers install, tutorials, reference, troubleshooting and plugin SDK.
- [ ] Real measured data for at least one reference design, with the comparison published.
- [ ] The tool never claims certification, and every result states its evidence level.
