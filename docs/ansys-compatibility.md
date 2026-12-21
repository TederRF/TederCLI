# Ansys version compatibility

antenna-cli supports Ansys Electronics Desktop (AEDT) **2024 R1 or later** through
PyAEDT 1.9.x, plus HFSS Student 2025 R2.

## Matrix

| AEDT | Licence | Status | Evidence |
|---|---|---|---|
| 2024 R1 (`v241`) | Full | Verified | Real-HFSS integration test, 3 family goldens, 2 Ansys toolkit models (below) |
| 2025 R2 (`v252`) | Student | Verified during 0.1.0 development | Real solves before the full install replaced Student on the development machine |
| 2024 R2, 2025 R1, 2025 R2, 2026 R1 | Full | Detected and selectable, not yet verified | Run the `hfss` workflow with `aedt_version` set, on a runner that has that release |
| 2023 R2 and older | Any | Refused (`AEDT_TOO_OLD`) | Below the supported floor |

## How the version is chosen

1. `--profile student` or `ANTENNA_PROFILE=student` forces HFSS Student 2025 R2.
2. Otherwise the full-AEDT profile is used when one is installed. The Ansys installer sets
   `ANSYSEM_ROOT<vvv>` (for example `ANSYSEM_ROOT241=C:\Program Files\AnsysEM\v241\Win64`).
   Every such variable at 2024 R1 or later is listed by `antenna doctor`. The newest one
   with an `ansysedt` executable wins.
3. `ANTENNA_AEDT_VERSION=2025.2` selects a specific full release (`25.2`, `252` and
   `2025R2` also work).

```powershell
antenna doctor --json            # hfss.profiles lists Student and each full install
$env:ANTENNA_AEDT_VERSION = "2024.1"
antenna run antenna.yaml
```

### gRPC launch arguments

AEDT 2024 R1 only accepts the plain `-grpcsrv <port>` launch argument. PyAEDT 1.9 sends
that form when `PYAEDT_USE_PRE_GRPC_ARGS=True`, which antenna-cli sets by default together
with insecure local gRPC (`settings.grpc_secure_mode=False`). Without it, PyAEDT 1.9
fails on 2024 R1 with `Failed to start new AEDT gRPC session on port 0`. On a newer AEDT
that should use PyAEDT's newer transport arguments, set `PYAEDT_USE_PRE_GRPC_ARGS=False`
before running.

## Ansys reference repositories

The following Ansys repositories were studied for architecture, CI and AEDT-version
handling. All were cloned on 2026-12-21 and inventoried with REA (the antenna toolkit `src/`
tree has 653 files, 150 folders and no integrity issues). The Python source was then read
by hand.

| Repository | Licence | Targets | Used here for |
|---|---|---|---|
| [pyaedt-toolkits-antenna](https://github.com/ansys/pyaedt-toolkits-antenna) | MIT | Python 3.12+, PyAEDT via common ≥ 0.18, CI on AEDT 2026 R1 | Model study, 2024 R1 port, CI patterns |
| [pyaedt-toolkits-common](https://github.com/ansys/pyaedt-toolkits-common) | MIT | `pyaedt>=1.11.0`, `pydantic<2.15` | Backend/session design study |
| [ansys-aedt-toolkits-radar-explorer](https://github.com/ansys/ansys-aedt-toolkits-radar-explorer) | Apache-2.0 | Current AEDT | CI and packaging patterns |
| [pyaedt-examples](https://github.com/ansys/pyaedt-examples) | MIT | Current AEDT | Executable-example CI pattern |

### Antenna toolkit architecture

The toolkit has four layers:

1. **Antenna models** (`backend/antenna_models/`, 60 classes in 17 modules). Each class
   inherits `CommonAntenna` and goes through the same lifecycle:
   - `synthesis()` returns closed-form dimensions (Balanis-style formulas) from frequency,
     substrate permittivity and height. It works without AEDT.
   - `init_model()` creates the open region (`Radiation`, `PML` or `FEBI`).
   - `model_hfss()` writes every dimension as an HFSS design variable named
     `<parameter>_<antenna name>` and draws the geometry from those variables.
   - `setup_hfss()` assigns boundaries and ports from **object-name prefixes**:
     `gnd_`, `ant_` and `PerfE` sheets become PerfE; `coax_` gets a PerfE cap face;
     `port_lump_<name>` becomes a 50 Ω lumped port referenced to the touching conductor;
     `port_<name>` plus `port_cap_<name>` becomes a wave port.
   - Optional `create_lattice_pair()`, `create_3dcomponent()` and `duplicate_along_line()`.
2. **Toolkit API** (`backend/api.py`, `ToolkitBackend`), built on the common toolkit's
   `AEDTCommon`. It connects to AEDT, calls the model lifecycle, adds a setup and sweep,
   and exports far fields. The common toolkit keeps all state in one global pydantic
   `properties` object loaded from TOML.
3. **REST API** (Flask, from the common toolkit) wraps the same backend for the UI.
4. **PySide6 UI** plus a Typer CLI registered as a `pyaedt.cli` plugin.

The models are the reusable part. The API, REST and UI layers depend on the common
toolkit, which needs PyAEDT 1.11 or later and a single global session.

### Running toolkit models on AEDT 2024 R1

PyAEDT 1.9 already has every API the model classes call: `lumped_port`, `wave_port`,
`assign_perfecte_to_sheets`, `create_open_region`, `assign_lattice_pair`,
`get_antenna_data`, `add_from_toolkit`, and the `constants`, `file_utils` and
`general_methods` helpers. Only the far-field and PyVista plotting helpers need the
optional `pyvista` package. All 60 models import and synthesize offline on PyAEDT 1.9.

Three adjustments are needed to solve them. All are in
[`examples/ansys-toolkit/run_toolkit_model.py`](https://github.com/TederRF/TederCLI/blob/main/examples/ansys-toolkit/run_toolkit_model.py),
and none changes the toolkit's code:

1. Source checkouts have no package metadata. The script answers
   `importlib.metadata.version` for the toolkit packages.
2. `PYAEDT_USE_PRE_GRPC_ARGS=True` with insecure local gRPC (see above).
3. PyAEDT 1.9's report API (`post.get_solution_data`) evaluates every design variable
   through `GetObjType`, which AEDT 2024 R1 rejects over gRPC for the toolkit's
   parametric designs. The script reads S11 from HFSS's own Touchstone export instead.

Results on AEDT 2024.1 with PyAEDT 1.9.0, FR-4/Duroid defaults, 12 adaptive passes and
an interpolating sweep over ±20 % of 2.45 GHz:

| Toolkit model | Solve time | S11 minimum | At | Error versus 2.45 GHz |
|---|---|---|---|---|
| `RectangularPatchProbe` | 55.5 s | −8.8 dB | 2.345 GHz | −4.3 % |
| `PlanarInvertedF` | 36.0 s | −23.9 dB | 2.849 GHz | +16.3 % |

The toolkit's closed-form synthesis gives a reasonable first geometry, but not a
resonance on target. This is the gap antenna-cli's tune loop and validation gates close:
they solve, measure the frequency error, correct the geometry and gate the result.

### What was adopted from the Ansys repositories

- Workflows with `permissions: {}` at the top and per-job least privilege.
- Third-party actions pinned to commit SHAs, with the version in a comment.
- `persist-credentials: false` on every checkout.
- Workflow security audit with zizmor.
- Dependabot version-update cooldown, with grouped updates.
- A smoke test of the base install (no extras) on every OS, separate from the full suite.
- Licensed-HFSS jobs only on a self-hosted runner, never on pull requests, with per-step
  timeouts.
- A nightly job that tests the oldest and newest allowed dependency versions.

### What was not adopted

- The common toolkit's global mutable `properties` object and its Flask/thread session
  manager. antenna-cli passes explicit profiles and runs each solve in its own process.
- The `pyaedt.cli` plugin entry point and the dependency on `ansys-aedt-toolkits-common`.
  That dependency would raise the PyAEDT floor to 1.11 and the pydantic ceiling to < 2.15.
- Their `ansys/actions` composite actions. They assume PyAnsys infrastructure (bot tokens,
  licence-server secrets, PyAnsys doc hosting).
- Their practice of cancelling Dependabot pull requests. Our hosted jobs get no secrets
  and a read-only token, so Dependabot updates can be tested safely.
