# TederCLI

**From spec or image to verified Ansys HFSS antenna — CLI, Desktop Studio, and MCP server.**

[![PyPI](https://img.shields.io/pypi/v/tedercli.svg)](https://pypi.org/project/tedercli/)
[![CI](https://github.com/TederRF/TederCLI/actions/workflows/ci.yml/badge.svg)](https://github.com/TederRF/TederCLI/actions/workflows/ci.yml)
[![Docs](https://img.shields.io/badge/docs-GitHub%20Pages-blue.svg)](https://tederrf.github.io/TederCLI/)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-blue.svg)](pyproject.toml)

> **PyPI:** `tedercli` · **CLI:** `tedercli` (alias `antenna`) · **GUI:** `antenna-gui` · **Import:** `antenna_cli`

Design it. DRC-check it. Solve it in real **Ansys HFSS**. Ship it with a **five-gate validation report** and **SHA-256 manifest** — never fake numbers, never silent failures.

> **Not affiliated with Ansys.** Ansys Electronics Desktop, HFSS, and PyAEDT are separate user-licensed products. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

---

## Bring Your Image → Turn It Into a Patch Antenna (Beta)

Feed a **pixel grid, logo, SVG, or messy photo** straight into TederCLI. It traces the shape, preserves holes and sharp corners, attaches a 50-ohm microstrip feed, checks PCB rules, and sends it to HFSS.

| Original Image | DRC-Clean Copper Patch (2.45 GHz, FR-4) |
| :---: | :---: |
| <img src="docs/assets/wolf-input.png" alt="Original wolf head silhouette" width="260" /> | <img src="docs/assets/wolf-patch.png" alt="Wolf head microstrip patch antenna layout" width="380" /> |
| `517 × 562` PNG | **`IoU = 0.9923`** · **`38 / 38` holes** · **`0` DRC violations** · `42.1 × 53.5 mm` |

> **Note:** This wolf layout is a **pre-solve geometry demo (beta)** — DRC clean and ready for HFSS, but resonance tuning to `2.45 GHz` requires a full HFSS solve (no S11/gain claim is made before solving).

```bash
# 1. Pixelated / binary grid antenna (crisp 90° corners, zero bevels)
tedercli image trace pixel_patch.png --grid 12x12 --preserve-corners --keep all --bridge --fab-class lab --out outline.json

# 2. Clean logo or SVG (keeps interior cutouts and slots)
tedercli image trace logo.png --backend otsu --fab-class standard --min-iou 0.90 --out outline.json

# 3. Messy photo with background/watermark (opt-in CPU ONNX u2netp, ~4.7 MB)
tedercli image model download u2netp
tedercli image trace photo.jpg --backend onnx --role radiator --fab-class standard --out outline.json

# 4. Build, check DRC map, and solve in HFSS
tedercli design new --freq 2.45 --image outline.json --role radiator --family image-radiator --fab-class standard --out design.json
tedercli design drc-map design.json
tedercli sim submit design.json --farfield --wait
```

---

## Install (`pip`)

Requires **Python 3.12, 3.13, or 3.14**.

### Windows (PowerShell — real HFSS + all features)
```powershell
pip install "tedercli[all]"
tedercli --json doctor
```

### macOS & Linux (no HFSS — design, tracing, DRC, plots, Gerber/DXF, MCP)
```bash
pip install "tedercli[fab,plot,mcp,optimize,image-seg]"
tedercli --json doctor
```

*(Just want the lightweight CLI & tracing? Run **`pip install tedercli`**.)*

| Extra | Installs | What It Adds |
|---|---|---|
| `tedercli` | Core only | CLI, DRC, tracing (`otsu`, adaptive, Manhattan grid), GUI, validation |
| `tedercli[image-seg]` | `onnxruntime` | Opt-in CPU segmentation (`u2netp`, ~4.7 MB) for messy photos |
| `tedercli[hfss]` | `pyaedt`, `psutil` | Native Windows Ansys HFSS solves |
| `tedercli[fab]` | `gerbonara`, `ezdxf` | Gerber, drill, and DXF export |
| `tedercli[plot]` | `matplotlib` | S11, Smith chart, and 2D/3D pattern plots |
| `tedercli[mcp]` | `mcp` | MCP server for AI assistants |
| `tedercli[optimize]` | `optuna` | Optuna TPE optimizer backend |

---

## First Antenna in 60 Seconds

```bash
# Zero-license demo (no HFSS needed)
tedercli demo --out ./my-demo
tedercli design validate ./my-demo/design.json

# Full HFSS project workflow (Windows)
mkdir patch-demo && cd patch-demo
tedercli init --freq 2.45 --bandwidth 100 --size 50x50 --substrate fr4 --type patch-rect
tedercli run --dry-run
tedercli run
tedercli validate --run <run-id>
tedercli report <run-id> --out report.md
```

---

## Connect to AI Assistants (MCP — Easy Add & Remove)

`tedercli mcp` gives AI agents safe, schema-validated tools (`image_trace`, `design_new`, `design_drc_map`, `validate_run`, `sim_submit`) — **zero raw PyAEDT scripts**.

```bash
pip install "tedercli[mcp]"
# Find full path if needed:  Windows: `where tedercli`   macOS/Linux: `which tedercli`
```

### Google Antigravity
Add to `mcp_config.json` (**Settings → MCP Servers**), then reload:
```json
{ "mcpServers": { "tedercli": { "command": "tedercli", "args": ["mcp"] } } }
```
**Remove:** delete `"tedercli"` from `mcp_config.json` and reload.

### Claude Code
```bash
claude mcp add tedercli -- tedercli mcp   # Add
claude mcp list                           # Verify
claude mcp remove tedercli                # Remove
```

### Claude Desktop
Add to `%APPDATA%\Claude\claude_desktop_config.json` (Windows) or `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS):
```json
{ "mcpServers": { "tedercli": { "command": "tedercli", "args": ["mcp"] } } }
```
**Remove:** delete `"tedercli"` and restart Claude Desktop.

### VS Code · OpenCode · ChatGPT-Compatible MCP Clients
- **VS Code (`.vscode/mcp.json`):** `{ "servers": { "tedercli": { "command": "tedercli", "args": ["mcp"] } } }`
- **OpenCode (`opencode.json`):** `{ "mcp": { "tedercli": { "type": "local", "command": ["tedercli", "mcp"], "enabled": true } } }`
- **ChatGPT / Remote MCP:** point any MCP-compatible host to your local `tedercli mcp` (never expose HFSS unauthenticated on the public internet).
- **Remove:** delete the `"tedercli"` entry from your config file.

---

## Clean Uninstall

```bash
pip uninstall tedercli
# Optional: remove cached ONNX model (~4.7 MB)
# Windows: Remove-Item -Recurse -Force "$HOME\.tedercli"
# macOS/Linux: rm -rf ~/.tedercli
```

---

## Why Engineers Pick TederCLI

- **Real HFSS only:** Auto-detects AEDT 2024 R1+ and HFSS Student on Windows.
- **Five-gate evidence:** Input, pre-solve, solve-quality, result, and robustness gates + SHA-256 manifests.
- **RAM-safe planning:** Estimates peak RAM from mesh, vertices, and holes; selects `tasks=1` / solver plan automatically.
- **GUI + CLI + MCP parity:** Desktop Studio (`antenna-gui`) with interactive **Image / Pre-Trace** crop dialog exporting replayable `EditRecipe` JSON.
- **Fast iteration:** Warm AEDT reuse + content-addressed solve cache (v3).
- **Fab ready:** Gerber, drill, DXF, BOM, and notes — gated on a passing verdict.

## Links

- **Docs:** https://tederrf.github.io/TederCLI/ · **Integrations:** https://tederrf.github.io/TederCLI/integrations/ · **Researcher Guide:** https://tederrf.github.io/TederCLI/researcher-guide/
- **PyPI:** https://pypi.org/project/tedercli/ · **Issues:** https://github.com/TederRF/TederCLI/issues · **Security:** [SECURITY.md](SECURITY.md)

## Development

```bash
git clone https://github.com/TederRF/TederCLI.git
cd TederCLI
python -m pip install -e ".[dev,fab,plot,mcp,optimize,docs]"
ruff check . && ruff format --check . && mypy && pytest -m "not hfss" && python scripts/check_docs_sync.py
```

Licensed under [Apache-2.0](LICENSE).
