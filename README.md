# TederCLI

**Evidence-first antenna design, image-to-antenna synthesis, and Ansys HFSS validation — CLI, desktop GUI, and MCP server.**

[![PyPI](https://img.shields.io/pypi/v/tedercli.svg)](https://pypi.org/project/tedercli/)
[![CI](https://github.com/TederRF/TederCLI/actions/workflows/ci.yml/badge.svg)](https://github.com/TederRF/TederCLI/actions/workflows/ci.yml)
[![Docs](https://img.shields.io/badge/docs-GitHub%20Pages-blue.svg)](https://tederrf.github.io/TederCLI/)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13%20%7C%203.14-blue.svg)](pyproject.toml)

> **Naming:** PyPI package **`tedercli`** · CLI commands **`tedercli`** (alias **`antenna`**) · Desktop GUI **`antenna-gui`** · Python import **`antenna_cli`**.

TederCLI turns a specification or image (pixel grid, logo, SVG, or photo) into a DRC-checked planar antenna, runs it in **Ansys HFSS**, tunes it, and outputs a five-gate validation report and SHA-256 run manifest. A design that did not converge is never reported as working.

> **Not affiliated with Ansys.** Ansys Electronics Desktop, HFSS, and PyAEDT are separate user-licensed products and are not bundled with TederCLI. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

---

## Install on Any System (`pip`)

Requires **Python 3.12, 3.13, or 3.14**.

### Windows (PowerShell — required for real Ansys HFSS solves)
```powershell
python -m pip install --upgrade pip
pip install "tedercli[hfss,fab,plot,mcp,optimize,image-seg]"
tedercli --json doctor
```

### macOS & Linux (design, image tracing, DRC, plots, Gerber/DXF, MCP)
```bash
python3 -m pip install --upgrade pip
pip install "tedercli[fab,plot,mcp,optimize,image-seg]"
tedercli --json doctor
```

*(Real 3D EM solves require native licensed Ansys HFSS on Windows. Pre-solve design, image-to-antenna tracing, DRC maps, fabrication export, and MCP inspection run on Windows, macOS, and Linux.)*

### Optional Extras

| Extra | Installs | Purpose |
|---|---|---|
| `tedercli` | Core dependencies only | CLI, DRC, image tracing (`otsu`, adaptive, Manhattan grid), GUI, validation |
| `tedercli[image-seg]` | `onnxruntime` | Opt-in CPU segmentation (`u2netp`, ~4.7 MB) for messy photos |
| `tedercli[image]` | `vtracer`, `pyclipr` | Optional vector/polygon-offset libraries |
| `tedercli[hfss]` | `pyaedt`, `psutil` | Ansys HFSS solver integration (Windows) |
| `tedercli[fab]` | `gerbonara`, `ezdxf` | Gerber, Excellon drill, and DXF export |
| `tedercli[plot]` | `matplotlib` | S11, Smith chart, and 2D/3D pattern plots |
| `tedercli[mcp]` | `mcp` | MCP server for AI assistants |
| `tedercli[optimize]` | `optuna` | Optuna TPE optimizer backend |

---

## Quick Start

### 1. Create a zero-license demo bundle
```bash
tedercli demo --out ./my-demo
tedercli design validate ./my-demo/design.json
```

### 2. Design a standard antenna project
```bash
mkdir patch-demo && cd patch-demo
tedercli init --freq 2.45 --bandwidth 100 --size 50x50 --substrate fr4 --type patch-rect
tedercli run --dry-run
tedercli run                      # builds, tunes, and solves in local Windows HFSS
tedercli validate --run <run-id>
tedercli report <run-id> --out report.md
```

### 3. Image-to-Antenna (`image-radiator`)
```bash
# Crisp pixelated / binary grid antenna (zero rounded corners)
tedercli image trace pixel_patch.png --grid 12x12 --preserve-corners --keep all --bridge --fab-class lab --out outline.json

# Clean logo or SVG (keeps interior cutouts and slots)
tedercli image trace logo.png --backend otsu --fab-class standard --min-iou 0.90 --out outline.json

# Messy photo with background/watermark (asks before downloading u2netp ~4.7 MB once)
tedercli image model download u2netp
tedercli image trace photo.jpg --backend onnx --role radiator --fab-class standard --out outline.json

# Build, inspect DRC map, and solve
tedercli design new --freq 2.45 --image outline.json --role radiator --family image-radiator --fab-class standard --out design.json
tedercli design drc-map design.json
tedercli sim submit design.json --farfield --wait
```

---

## Connect to AI Assistants (MCP Onboarding)

TederCLI includes a built-in **MCP server** (`tedercli mcp`) that exposes structured, schema-validated antenna design, DRC, image tracing, and HFSS job tools — with **zero raw PyAEDT scripts** exposed to the AI agent.

Install MCP support first:
```bash
pip install "tedercli[mcp]"
```

Find your full command path (use this if an app cannot find `tedercli` on `PATH`):
- **Windows:** `where tedercli`
- **macOS/Linux:** `which tedercli`

### Google Antigravity
1. Open **Settings → MCP Servers → Add / Edit config** (`mcp_config.json`).
2. Add:
   ```json
   {
     "mcpServers": {
       "tedercli": {
         "command": "tedercli",
         "args": ["mcp"]
       }
     }
   }
   ```
3. Restart / reload Antigravity. Confirm tools like `doctor`, `image_trace`, `design_new`, and `design_drc_map` appear.
- **Remove:** Delete the `"tedercli"` block from `mcp_config.json` and reload.

### Claude Code
```bash
# Add
claude mcp add tedercli -- tedercli mcp

# Verify
claude mcp list

# Remove
claude mcp remove tedercli
```

### Claude Desktop
1. Open the config file:
   - **Windows:** `%APPDATA%\Claude\claude_desktop_config.json`
   - **macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`
2. Add the same `"tedercli"` block under `"mcpServers"`:
   ```json
   {
     "mcpServers": {
       "tedercli": {
         "command": "tedercli",
         "args": ["mcp"]
       }
     }
   }
   ```
3. Restart Claude Desktop.
- **Remove:** Delete the `"tedercli"` block and restart Claude Desktop.

### VS Code / OpenCode / ChatGPT-Compatible MCP Clients
- **VS Code (`.vscode/mcp.json`):**
  ```json
  {
    "servers": {
      "tedercli": {
        "command": "tedercli",
        "args": ["mcp"]
      }
    }
  }
  ```
- **OpenCode (`opencode.json`):**
  ```json
  {
    "mcp": {
      "tedercli": {
        "type": "local",
        "command": ["tedercli", "mcp"],
        "enabled": true
      }
    }
  }
  ```
- **ChatGPT / Remote MCP Clients:** Run TederCLI locally on your machine with an MCP-compatible host/connector pointing to `tedercli mcp`. (Never expose an unauthenticated HFSS server directly to the public internet.)
- **Remove:** Delete the `"tedercli"` entry from your client config file.

---

## Clean Uninstall

```bash
pip uninstall tedercli
# Optional: remove cached ONNX segmentation model (~4.7 MB)
# Windows PowerShell: Remove-Item -Recurse -Force "$HOME\.tedercli"
# macOS/Linux:        rm -rf ~/.tedercli
```

---

## Key Features

- **Real HFSS only:** Auto-detects licensed Ansys Electronics Desktop 2024 R1+ and HFSS Student on Windows (`ANTENNA_AEDT_VERSION` selects a specific version).
- **Five-gate validation & provenance:** Input, pre-solve, solve-quality, result, and robustness gates with JSON Schema reports and SHA-256 artifact hashes.
- **RAM-safe solver planning:** Estimates peak RAM from mesh elements, vertex count, and hole count, with `tasks=1` serial sweep planning and cache v3 invalidation.
- **Desktop GUI (`antenna-gui`):** Design & Tune, Project, Runs & Evidence, and Log tabs — plus a Tkinter pre-trace crop/route editor (`EditRecipe` JSON).
- **Fast iteration:** Warm AEDT desktop reuse per tune session and content-addressed solve cache.
- **Fabrication handoff:** Gerber, drill, DXF, BOM, and fab notes gated on a passing verdict.

## Documentation & Links

- **Full Documentation:** https://tederrf.github.io/TederCLI/
- **AI Integrations Guide:** https://tederrf.github.io/TederCLI/integrations/
- **Researcher Guide:** https://tederrf.github.io/TederCLI/researcher-guide/
- **Image-to-Antenna Tutorial:** [docs/tutorials/image.md](docs/tutorials/image.md)
- **Ansys Compatibility:** [docs/ansys-compatibility.md](docs/ansys-compatibility.md)
- **GUI Guide:** [docs/gui.md](docs/gui.md)
- **PyPI:** https://pypi.org/project/tedercli/
- **Issues:** https://github.com/TederRF/TederCLI/issues
- **Security:** [SECURITY.md](SECURITY.md)

## Development

```bash
git clone https://github.com/TederRF/TederCLI.git
cd TederCLI
python -m pip install -e ".[dev,fab,plot,mcp,optimize,docs]"
ruff check .
ruff format --check .
mypy
pytest -m "not hfss"
python scripts/check_docs_sync.py
```

Licensed under [Apache-2.0](LICENSE). See [NOTICE](NOTICE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
