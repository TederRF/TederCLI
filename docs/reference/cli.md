# CLI reference

Global options:

```text
antenna [--json] [--home PATH] [--profile student|ansys] [--no-cache]
        [--quiet] [--verbose] [--no-color] [--yes] COMMAND
```

| Global option | Description |
|---|---|
| `--json` | Emit single-line machine-readable JSON on stdout |
| `--home PATH` | State directory (default: `$ANTENNA_HOME` or `./.antenna`) |
| `--profile student\|ansys` | Select HFSS installation (default: `$ANTENNA_PROFILE`, else auto-detect full Ansys first) |
| `--no-cache` | Force a fresh HFSS solve instead of reusing `.solve_cache/` |
| `--quiet` | Suppress progress and non-essential stderr messages |
| `--verbose` | Emit detailed progress on stderr |
| `--no-color` | Disable colored output (`NO_COLOR`) |
| `--yes` | Answer yes to confirmation prompts |

## Commands

| Command | Purpose |
|---|---|
| `init` | Write a validated `antenna.yaml` project file |
| `run` | Design → tune → validate → report (`--dry-run`, `--config`, `--farfield/--no-farfield`) |
| `watch` | Re-run DRC/preview on project-file changes (`--solve` to solve) |
| `doctor` | Environment, package, active HFSS install, and session checks |
| `demo` | Create a zero-license pre-solve demo bundle (no Ansys HFSS required) |
| `schema` | Print JSON Schemas for public data models |
| `explain <type>` | Principle, sizing, expected performance, HFSS recipe, and evidence for an antenna type |
| `recommend` | Ranked type/substrate candidates with reasons |
| `image trace` | Trace a PNG/JPG/SVG silhouette into a clean outline JSON and preview PNG |
| `synth` | Closed-form starting dimensions for a family (no HFSS) |
| `design new\|validate\|show` | Create, validate (DRC + mesh estimate), and inspect designs |
| `validate [DESIGN \| --run ID]` | Five-gate evidence report |
| `sim submit\|status\|logs\|cancel\|results` | Job lifecycle (`--wait`, `--timeout`, `--request-id`, `--state`, `--follow`) |
| `jobs list` | List queued, running, done, failed, and cancelled jobs |
| `tune` | Two-knob scale/match tuning |
| `optimize` | N-parameter optimization with Nelder-Mead or Optuna |
| `create` | Image/spec → design → tune → report (`--export-fab`) |
| `sweep` | Solve one design across HFSS variable values (`--var`, per-solve backend) |
| `yield` | Monte Carlo tolerance study (`--run`, `--samples`, `--min-yield`) |
| `bench` | Canonical reference benchmark suite (`--list`, `--only`) |
| `array build` | Copy a run's element into a finite array design (`--grid`, `--spacing`) |
| `import gerber` | Import a Gerber/DXF folder into a design JSON |
| `export model` | Export a run's 3D model through HFSS (`--format step\|sat`) |
| `export fab` | Gerber/drill/DXF/BOM export (refuses unsimulated or failing runs unless `--allow-failing`) |
| `runs list\|show\|best\|compare\|export\|replay\|cleanup` | Run history and evidence |
| `compare --run-a A --run-b B` | Run-vs-run comparison |
| `compare --run R --measured board.s1p` | Simulated-vs-measured S11 comparison |
| `compare --simulated solve.s1p --target GHZ --measured board.s1p` | Compare saved traces without a run database |
| `match FILE.s1p --band START:STOP` | Rank finite-Q L networks across a band |
| `report <run>` | Standalone Markdown evidence report |
| `manifest <run>` | Manifest and artifact SHA-256 hash verification |
| `analyze metrics\|plot` | Metrics and plots (`s11`, `smith`, `pattern2d`, `pattern3d`) |
| `families list\|schema\|test` | Family catalogue and six type-pack self-checks |
| `kb list\|show` | Cited `substrates`, `feeds`, `types`, and `techniques` |
| `hfss sessions\|cleanup` | Session inspection and safe cleanup |
| `gui` | Antenna Studio desktop application |
| `mcp` | MCP server over stdio |

### RF measurements and matching

Install `tedercli[measurement]` for Touchstone comparison and matching. Band endpoints
are in GHz. Comparison normalizes both one-port files to 50 Ω and calculates RMS
error only inside their shared frequency range. Resonance and bandwidth are computed
from native samples. A sweep-edge minimum or a truncated −10 dB band is reported as
indeterminate. Frequency and bandwidth deltas use simulation minus measurement.

```sh
tedercli compare --run RUN --measured board.s1p --band 2.3:2.6 --reference-plane "SMA launch" --out comparison.json
tedercli match board.s1p --band 2.40:2.48 --q-l 40 --q-c 100
```

`--reference-plane` records the operator's declaration. Without it the comparison
is exploratory. `match` ranks in-band improvement from 0.1–100 nH and 0.1–100 pF
E24 values. Q is constant in this model. Check layout parasitics and component
self-resonance before selecting parts. These calculations use saved traces and
require no solver.

The tolerance study additionally reports full-band sampled yield, the worst sampled
case, and Pearson correlations with dielectric constant, thickness, loss tangent
and etch. Interpret correlations as screening, and check coverage and sample count
before quoting yield.

Every `--json` response includes `ok`, `schema_version` (`"2"`), `request_id`, and `duration_ms`.
Errors return stable exit codes and sub-codes; see [Exit codes](../exit-codes.md).
