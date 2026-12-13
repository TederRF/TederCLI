# antenna-cli

Image-to-antenna design, tuning and simulation from the command line, built for
**Ansys HFSS Student**. It is driven by a JSON CLI (`antenna`) and an MCP server
(`antenna mcp`, stdio).

Give it a clean silhouette or logo (PNG, JPG, SVG) and a target spec. It traces the
image into a manufacturable outline, picks an antenna type, feed and substrate from a
cited knowledge base, synthesizes a starting design, checks fabrication rules and the
HFSS Student mesh limits, then simulates and tunes it. Every run ends in an honest
**pass or fail** with the achieved numbers. A design that did not converge is never
reported as working.

> Status: alpha (`0.1.0.dev0`). HFSS and PyAEDT are separate, user-licensed products and
> are not distributed with this project. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Quick start (Windows, HFSS Student 2025 R2)

```powershell
pip install -e .[fab,plot,mcp,hfss]
antenna doctor --json                 # checks Python, packages, HFSS Student, ports, locks
antenna kb show substrates fr4        # cited material data
antenna recommend --freq 2.45 --size 40x40 --json
antenna image trace logo.png --role radiator --out outline.json
antenna create --image logo.png --freq 2.45 --engine fake --out runs/demo
```

`--engine fake` uses a synthetic response for testing and demos. Its results are
labelled `engine: fake` everywhere and are **not** simulation results. Use
`--engine hfss` for real solves.

## What it does

| Stage | Command |
|---|---|
| Environment check | `antenna doctor` |
| Knowledge base | `antenna kb list\|show` |
| Recommendation | `antenna recommend` |
| Image tracing | `antenna image trace` |
| Analytic synthesis | `antenna synth` |
| Design and DRC | `antenna design new\|validate\|show` |
| Job queue | `antenna sim submit\|status\|logs\|cancel\|results`, `antenna jobs list` |
| History and analysis | `antenna runs list\|show\|compare\|best`, `antenna analyze metrics\|plot` |
| Tuning | `antenna tune`, `antenna create` |
| Fabrication | `antenna export fab`, `antenna report` |
| Agents | `antenna mcp` |

All commands accept `--json` and return stable exit codes (see `docs/exit-codes.md`).

## HFSS Student limits

The default solver profile is `student`: 64,000 volume and 8,000 surface mesh elements,
four cores, one task, one writer per project, and the mandatory PyAEDT flags. A mesh
budget estimator runs before every solve and either simplifies the design or stops with
`STUDENT_MESH_LIMIT`.

Each solve runs in its own child process, so `antenna sim cancel` and the solve timeout
really stop a hung AEDT call. Only the AEDT session a job launched is ever stopped.
`antenna hfss sessions` lists running sessions and which run owns them. See
[docs/hfss-student.md](docs/hfss-student.md).

## Documentation
- [Roadmap and real-HFSS status](docs/roadmap.md)
- [Antenna types reference](docs/antenna-types-reference.md)
- [Industry-standard CLI plan](docs/industry-cli-plan.md)
- [Enterprise architecture (draft, under review)](docs/enterprise-architecture.md)
- [Exit codes](docs/exit-codes.md)

## Development

```powershell
. .\antenna-cli\scripts\dev-env.ps1     # from the workspace root
& $ANTENNA_PY -m pytest antenna-cli\tests
```

Real-solver tests carry the `hfss` marker and are skipped unless `--run-hfss` is given.

## License

Apache-2.0. See [LICENSE](LICENSE).
