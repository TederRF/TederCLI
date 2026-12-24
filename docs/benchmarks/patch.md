# Rectangular patch on FR-4

[Back to all antenna cases](index.md)

[Read the follow-up mesh and model sensitivity study](patch-refinement.md)

![Front and back copper for the exact benchmark patch](figures/patch.png)

The archived 50 × 50 mm board uses a 1.524 mm substrate, relative permittivity 4.4,
loss tangent 0.02 and a 50 Ω inset feed. Both runs use the same geometry file.

## Solver results

![S11 curves for HFSS and openEMS, with a vertical marker at 2.45 GHz](figures/patch-s11.png)

| Quantity | HFSS 2024.1 | openEMS 0.37.0 |
| --- | ---: | ---: |
| Simulated resonance | 2.471 GHz | 2.275 GHz |
| S11 at 2.45 GHz | −13.49 dB | −1.72 dB |
| S11 at simulated resonance | −30.20 dB | −19.37 dB |
| Sampled −10 dB bandwidth | 63 MHz | 65 MHz |
| Solver stopping evidence | ΔS = 0.0080 | Energy −40.12 dB after 5,874 steps |
| Mesh | 7,101 elements | 117,351 cells |

The 196 MHz difference is 7.9% of the HFSS resonance. The openEMS run uses PEC
copper sheets, PML boundaries, a grid-discretized lumped feed and dielectric conductivity
set from the loss tangent at 2.45 GHz. HFSS uses its finite conductivity, radiation boundary
and adaptive mesh setup. Energy decay is a time-domain stopping check. Mesh refinement
and port equivalence still need to be established before claiming agreement.

## Downloads

- Shared [geometry and specification](data/patch/design.json)
- HFSS [Touchstone](data/patch/results.s1p), [metrics](data/patch/metrics.json),
  [convergence log](data/patch/convergence.conv) and [original run manifest](data/patch/manifest.json)
- openEMS [Touchstone](data/patch/openems.s1p), [generated model XML](data/patch/setup.xml)
  and [run record](data/patch/openems-run.json)

The HFSS manifest is the original run record. This page exports the evidence files listed above.

## Reproduce

In a checkout with Python 3.12 or later, install the plotting extra and regenerate the
figure using the saved files. This step runs without an Ansys license or openEMS.

```sh
python -m pip install '.[plot]'
python scripts/build_benchmark_gallery.py --out benchmark-preview
```

To generate fresh solver data, install [openEMS and CSXCAD bindings](https://docs.openems.de/en/stable/install/index.html)
in a separate environment and run with that environment's Python. The GitHub **openEMS
benchmark** workflow installs the pinned Windows package and publishes a downloadable
run artifact. Linux users can run the same recipe with the official bindings installed.

```sh
python scripts/openems_patch.py docs/benchmarks/data/patch/design.json patch-openems
```

Use `--setup-only` to generate the model without starting FDTD. Choose a new output
directory each time. On Windows x64 with Python 3.13, the workflow's PowerShell
wrapper also downloads and verifies the pinned solver package:

```powershell
.\scripts\test-openems.ps1 -Output patch-openems
```

The benchmark uses openEMS directly. The [VisualOpenEMS](https://github.com/istra711/VisualOpenEMS)
checkout at `77870202afcf6573b536967fb9938b21ac54dee8` passed 22 selected project,
geometry and mesh tests with CSXCAD 0.7.0. Its separate `tests/smoke_patch.py` also
wrote Touchstone and near-field-to-far-field outputs. That upstream smoke test reached
its 8,000-step cap before its energy target, so its outputs serve as workflow evidence.
