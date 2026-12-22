# TederCLI

**Evidence-first antenna design for Ansys HFSS, with a CLI and a desktop studio.**

[![CI](https://github.com/TederRF/TederCLI/actions/workflows/ci.yml/badge.svg)](https://github.com/TederRF/TederCLI/actions/workflows/ci.yml)
[![Release](https://github.com/TederRF/TederCLI/actions/workflows/release.yml/badge.svg)](https://github.com/TederRF/TederCLI/actions/workflows/release.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-blue.svg)](pyproject.toml)

> **Naming:** Repository **TederCLI** · Python package **`antenna-cli`** · CLI **`antenna`** · Desktop GUI **`antenna-gui`** ("Antenna Studio").

TederCLI turns a requirement into a manufacturable planar antenna, runs it through HFSS,
tunes it, and tells you exactly what the evidence supports. Every result carries an evidence
level, a five-gate validation report and a tamper-evident run manifest. A design that did
not converge is never reported as working. Every result comes from a real Ansys HFSS solve.

> **Not affiliated with Ansys.** Ansys Electronics Desktop, HFSS and PyAEDT are separate,
> user-licensed products and are not distributed with this project. See
> [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Highlights

- **Desktop GUI and CLI.** `antenna-gui` / `antenna gui` for interactive design, projects,
  run history, validation and reports; `antenna` for scripting and CI.
- **Real HFSS only.** Every solve runs in Ansys HFSS. Full Ansys Electronics Desktop
  2024 R1 or later and HFSS Student are auto-detected; `ANTENNA_AEDT_VERSION` picks a
  release (see [Ansys compatibility](docs/ansys-compatibility.md)).
- **Evidence, not just a pass/fail.** Input, pre-solve, solve-quality, result and robustness
  gates; physics sanity checks; JSON Schema-versioned reports; SHA-256 artifact hashes.
- **Fast iteration.** One AEDT desktop per tune session and a content-addressed solve cache.
  Repeating an identical solve returns in about a second instead of re-running HFSS.
- **Optimisation.** Two-knob `tune`, plus N-parameter `optimize` with a built-in
  Nelder-Mead backend and optional Optuna TPE.
- **Fabrication handoff.** Gerber, drill, DXF, BOM and fabrication notes, gated on a real
  passing verdict.
- **Extensible.** Knowledge base with citations, family plugins through a stable
  `antenna_cli.sdk`, and an MCP server for agents.

## Quick start

### Install from source

```powershell
git clone https://github.com/TederRF/TederCLI.git
cd TederCLI
python -m pip install -e ".[hfss,fab,plot,mcp,optimize]"
antenna doctor --json
```

### Desktop app

Download `tedercli-windows-x64.zip` from the latest release, extract it and run
`antenna-gui/antenna-gui.exe`. No Python is needed for design, projects,
reports, cached solves or the MCP server. For real HFSS solves, set `ANTENNA_PYTHON` to a
Python 3.12 that has `antenna-cli[hfss]` and Ansys installed.

Build it yourself:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-standalone.ps1
```

### First design

```powershell
mkdir patch-demo; cd patch-demo
antenna init --freq 2.45 --bandwidth 100 --size 50x50 --substrate fr4 --type patch-rect
antenna run --dry-run
antenna run                      # design, tune and verify in HFSS on this machine
antenna validate --run <run-id>
antenna report <run-id> --out report.md
```

## GUI

`antenna-gui` has four tabs:

| Tab | What it does |
|---|---|
| **Design & Tune** | Frequency, bandwidth, board size, substrate, family, engine, tolerance and far-field; recommend, preview and run/tune with live progress and cancel |
| **Project** | Create or open `antenna.yaml`, then run the full design-to-report pipeline |
| **Runs & Evidence** | Run history, five-gate validation, manifest integrity, Markdown reports, evidence export |
| **Log** | Timestamped progress, cache hits, desktop reuse and errors |

The GUI calls the same service layer as the CLI and never launches AEDT on the UI thread.
See [docs/gui.md](docs/gui.md).

## Project file

`antenna init` writes the only file you need to commit:

```yaml
schema_version: "2"
project: wifi_2450
spec:
  freq_ghz: 2.45
  bandwidth_mhz: 100
  size_mm: [50, 50]
  substrate: fr4
  s11_max_db: -10
  f0_tol_pct: 1.0
selection:
  type: patch-rect
  family: patch-rect
solver:
  engine: hfss
  profile: auto
  farfield: false
optimization:
  enabled: true
  max_evaluations: 8
validation:
  convergence:
    max_delta_s: 0.01
artifacts:
  directory: runs
```

`antenna run` executes design -> tune -> validate -> report. `--dry-run` stops after design,
DRC and mesh estimation. `antenna watch` re-runs DRC and the preview when the file changes
and never solves unless `--solve` is given.

## Validation and reproducibility

Every run writes:

- `manifest.input.json` before the solve and `manifest.json` after it, with tool, solver,
  profile, material, design hash, mesh, timing and artifact hashes.
- `validation.json` with the five gates and an explicit evidence level.
- `metrics.json`, `verdict.json`, `s11.csv`, `results.s1p`, `hfss_native.s1p` and solver
  diagnostics.

```powershell
antenna validate --run <run-id>      # gates and evidence level
antenna manifest <run-id>            # recompute artifact hashes
antenna compare --run-a A --run-b B
antenna compare --run A --measured board.s1p
```

`--json` output is versioned (`schema_version: "2"`) and includes `request_id` and
`duration_ms`. Exit codes are stable; see [docs/exit-codes.md](docs/exit-codes.md).

## Validated families

The catalogue is explicit about evidence:

| Family | f0 (target 2.45 GHz) | S11 at f0 | -10 dB bandwidth | Final delta-S |
|---|---|---|---|---|
| `patch-rect` | 2.471 GHz | -30.2 dB | 63 MHz | 0.0080 |
| `patch-shorted` | 2.450 GHz | -16.8 dB | 42 MHz | 0.0092 |
| `patch-u-slot` | 2.478 GHz | -31.3 dB | 56 MHz | 0.0058 |
| `slot` | 2.450 GHz | -12.5 dB | 238 MHz | 0.0084 |
| `dipole-printed` | 2.436 GHz | -21.4 dB | 420 MHz | 0.0057 |
| `image-slot` | 2.478 GHz | -12.3 dB | 56 MHz | 0.0044 |
| `image-ground-cut` | 2.471 GHz | -19.2 dB | 49 MHz | 0.0041 |

Every family above is a real Ansys HFSS 2024 R1 golden on FR-4, tuned and then verified on
the fine mesh (`tests/golden/families/`, replayed by `pytest --run-hfss`). Families that
did not pass a golden were removed; see `CHANGELOG.md`.

Goldens are in [tests/golden/families](tests/golden/families) and can be regenerated on a
licensed Windows host:

```powershell
python scripts/run_family_goldens.py --only patch-rect
pytest tests/integration/test_family_goldens.py --run-hfss
```

## Commands

| Area | Commands |
|---|---|
| Project | `init`, `run`, `watch` |
| Design | `recommend`, `explain`, `synth`, `image trace`, `design new\|validate\|show` |
| Simulation | `sim submit\|status\|logs\|cancel\|results`, `jobs list`, `tune`, `optimize`, `sweep`, `yield`, `bench`, `create` |
| Evidence | `validate`, `manifest`, `compare`, `report`, `runs ...`, `analyze ...` |
| Fabrication / I/O | `array build`, `import gerber`, `export model`, `export fab` |
| Extensibility | `families list\|schema\|test`, `kb list\|show` |
| Interfaces | `gui`, `mcp`, `schema`, `doctor`, `hfss sessions\|cleanup` |

Full reference: [docs/reference/cli.md](docs/reference/cli.md).

## Development

```powershell
python -m pip install -e ".[dev,hfss,fab,plot,mcp,optimize]"
ruff check .
ruff format --check .
mypy
pytest --cov --cov-fail-under=65
```

Real-HFSS tests carry the `hfss` marker and are skipped unless `--run-hfss` is passed. See
[CONTRIBUTING.md](CONTRIBUTING.md) and [docs/support-matrix.md](docs/support-matrix.md).

## Documentation

- [GitHub Pages site](https://tederrf.github.io/TederCLI/)
- [AI & IDE integrations (Antigravity, VS Code, OpenCode, Kiro)](docs/integrations.md)
- [Tutorials](docs/tutorials/patch.md)
- [Desktop GUI](docs/gui.md)
- [Validation gates](docs/reference/validation.md)
- [Family plugin SDK](docs/plugin-sdk.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Performance](docs/performance.md)
- [Support matrix](docs/support-matrix.md)
- [Release checklist](docs/release-checklist.md)

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and our
[Code of Conduct](CODE_OF_CONDUCT.md). For security issues, follow
[SECURITY.md](SECURITY.md) and do not open a public issue.

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE). Simulation evidence supports
engineering review; it is not certification.
