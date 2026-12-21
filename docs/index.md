# antenna-cli

Design, simulate, tune and validate planar antennas with Ansys HFSS. The same service layer
is available through the `antenna` CLI, the `antenna-gui` desktop application and an MCP
server. Every result carries an evidence level, validation gates and a tamper-evident
manifest.

## Install

```powershell
python -m pip install "antenna-cli[hfss,fab,plot]"
```

For the desktop app, use the standalone `antenna-gui.exe` from a release, or run:

```powershell
antenna gui
```

## 60-second tour

```powershell
antenna doctor --json
antenna init --freq 2.45 --bandwidth 100 --size 50x50 --substrate fr4 --type patch-rect
antenna run --dry-run
antenna run --engine fake          # synthetic only, clearly labelled
antenna run --engine hfss          # real simulation on this machine
antenna validate --run <run-id>
antenna report <run-id> --out report.md
```

## What you get

- 19 parametric planar families plus image-traced radiators, slots and ground cuts.
- Real HFSS and fake engines. Fake output is always `simulated: false`.
- Adaptive-mesh convergence gate, physics sanity checks and a five-gate evidence report.
- Content-addressed solve cache and one AEDT desktop per tune session.
- JSON CLI with stable exit codes, JSON Schemas, run manifests and artifact hashes.
- Desktop GUI for design, projects, run history, validation and reports.

## Where to go next

- [2.45 GHz patch from zero](tutorials/patch.md)
- [Desktop GUI](gui.md)
- [Validation gates](reference/validation.md)
- [Troubleshooting by sub-code](troubleshooting.md)
