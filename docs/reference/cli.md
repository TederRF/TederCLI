# CLI reference

Global options:

```
antenna [--json] [--home PATH] [--profile student|ansys] [--no-cache]
        [--quiet] [--verbose] [--no-color] [--yes] COMMAND
```

| Command | Purpose |
|---|---|
| `init` | Write a validated `antenna.yaml` project file |
| `run` | Design -> tune -> validate -> report (`--dry-run`, `--config`) |
| `watch` | Re-run DRC/preview on project-file changes (`--solve` to solve) |
| `doctor` | Environment, package, HFSS, port and session checks |
| `recommend` | Ranked type/substrate candidates with reasons |
| `synth` | Closed-form starting dimensions |
| `design new|validate|show` | Create and inspect designs |
| `validate [DESIGN | --run ID]` | Five-gate evidence report |
| `sim submit|status|logs|cancel|results` | Job lifecycle; `--follow`, `--request-id`, `--wait` |
| `tune` | Two-knob scale/match tuning |
| `optimize` | N-parameter optimization with Nelder-Mead or Optuna |
| `create` | Image/spec -> design -> tune -> report |
| `runs list|show|best|compare|export|replay|cleanup` | Run history and evidence |
| `compare --run-a A --run-b B` | Run-vs-run comparison |
| `compare --run R --measured board.s1p` | Simulated-vs-measured S11 |
| `report <run>` | Standalone Markdown evidence report |
| `manifest <run>` | Manifest and artifact hash verification |
| `analyze metrics|plot` | Metrics and plots |
| `export fab` | Gerber/drill/DXF/BOM export |
| `families list|schema|test` | Family catalogue and six type-pack checks |
| `kb list|show` | Cited substrates, feeds, types and techniques |
| `hfss sessions|cleanup` | Session inspection and safe cleanup |
| `schema` | JSON Schemas for public models |
| `gui` | Antenna Studio desktop application |
| `mcp` | MCP server over stdio |

Every `--json` response includes `schema_version`, `request_id` and `duration_ms`.
Errors keep the stable `error.exit_code`/`error.subcode` contract.
