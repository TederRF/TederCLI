---
hide:
  - navigation
---

<div class="teder-hero" markdown>
# TederCLI (`antenna-cli`)

Evidence-first antenna design, validation, and automation harness for **Ansys HFSS** — shared across a CLI (`antenna`), desktop GUI (`antenna-gui`), and MCP server (`antenna mcp`).

[Get started](tutorials/patch.md){ .md-button .md-button--primary }
[CLI reference](reference/cli.md){ .md-button }
[Change status](change-status.md){ .md-button }
</div>

> **Status:** Supervised engineering prototype (`0.1.0`). Seven planar PCB families have passing real-HFSS 2024 R1 goldens. Newer schema v2 capabilities remain under acceptance testing; see [Change status](change-status.md) for the exact record.
>
> **Naming:** Repository **TederCLI** · Python package **`antenna-cli`** · CLI command **`antenna`** · Desktop GUI **`antenna-gui`** ("Antenna Studio").

## Why TederCLI

<div class="teder-grid" markdown>
<div class="teder-card" markdown>
### Preflight before compute
Strict Pydantic schemas, 2D DRC, port connectivity checks, and mesh-budget estimation run locally before AEDT ever launches.
</div>
<div class="teder-card" markdown>
### Five evidence gates
`input`, `pre_solve`, `solve_quality`, `result`, and `robustness` gates report explicit `pass`, `fail`, `warn`, `not_run`, or `skipped` states.
</div>
<div class="teder-card" markdown>
### Tamper-evident manifests
Every run writes `manifest.json` with SHA-256 hashes of every artifact, tool/solver versions, design hash, and timing.
</div>
<div class="teder-card" markdown>
### Fast iteration & caching
Reuses one AEDT desktop per tune session and caches identical designs by content hash under `.solve_cache/`.
</div>
<div class="teder-card" markdown>
### Agent-safe MCP server
CLI, GUI, and MCP share one `service.py` layer with versioned JSON envelopes (`schema_version: "2"`), exit codes, and idempotent `request_id` retries.
</div>
<div class="teder-card" markdown>
### Sim-to-real comparison
Compare simulated Touchstone curves directly against measured VNA `.s1p` files with `antenna compare`.
</div>
</div>

## Quickstart

=== "Install from source"

    ```powershell
    git clone https://github.com/TederRF/TederCLI.git
    cd TederCLI
    python -m pip install -e ".[hfss,fab,plot,mcp,optimize]"
    antenna doctor --json
    ```

=== "First project"

    ```powershell
    mkdir patch-demo; cd patch-demo
    antenna init --freq 2.45 --bandwidth 100 --size 50x50 --substrate fr4 --type patch-rect
    antenna run --dry-run          # design, DRC and mesh estimate only
    antenna run                    # tune and verify in HFSS
    antenna runs list              # copy the <run-id>
    antenna validate --run <run-id>
    antenna report <run-id> --out report.md
    ```

=== "Verify & compare"

    ```powershell
    antenna manifest <run-id>
    antenna compare --run-a <id-a> --run-b <id-b>
    antenna compare --run <run-id> --measured board.s1p
    ```

## Family Validation Status

| Family | Status | f0 (GHz) | S11 at f0 (dB) | -10 dB BW (MHz) |
|---|---|---:|---:|---:|
| `patch-rect` | <span class="teder-badge teder-badge--ok">Golden pass</span> | 2.471 | -30.20 | 63 |
| `patch-shorted` | <span class="teder-badge teder-badge--ok">Golden pass</span> | 2.450 | -16.78 | 42 |
| `patch-u-slot` | <span class="teder-badge teder-badge--ok">Golden pass</span> | 2.478 | -31.29 | 56 |
| `slot` | <span class="teder-badge teder-badge--ok">Golden pass</span> | 2.450 | -12.53 | 238 |
| `dipole-printed` | <span class="teder-badge teder-badge--ok">Golden pass</span> | 2.436 | -21.44 | 420 |
| `image-slot` | <span class="teder-badge teder-badge--ok">Golden pass</span> | 2.478 | -12.29 | 56 |
| `image-ground-cut` | <span class="teder-badge teder-badge--ok">Golden pass</span> | 2.471 | -19.19 | 49 |
| `slot-switched` | <span class="teder-badge teder-badge--pending">Pending golden</span> | — | — | — |
| `mimo-patch-2` | <span class="teder-badge teder-badge--pending">Pending golden</span> | — | — | — |

## Workflow

```mermaid
flowchart LR
  A["Spec / antenna.yaml"] --> B["Synthesize & Design"]
  B --> C["DRC + Mesh Preflight"]
  C --> D["HFSS Solve (isolated subprocess)"]
  D --> E["5-Gate Validation + Manifest"]
  E --> F["Report / VNA Compare / Fab Export"]
```

## Explore the Documentation

- **Tutorials:** [2.45 GHz patch from zero](tutorials/patch.md) · [Image to antenna](tutorials/image.md) · [Researcher guide](researcher-guide.md)
- **Guides:** [Desktop GUI](gui.md) · [AI & IDE integrations (Antigravity, VS Code, OpenCode, Kiro)](integrations.md) · [Compare measured data](how-to/measured.md) · [Attach to AEDT](how-to/aedt.md) · [Fix mesh limit](how-to/mesh-limit.md)
- **Reference:** [CLI commands](reference/cli.md) · [Validation gates](reference/validation.md) · [Exit codes](exit-codes.md) · [Support matrix](support-matrix.md)
- **Status & Integrity:** [Change status](change-status.md) · [Troubleshooting](troubleshooting.md) · [Ansys compatibility](ansys-compatibility.md)
