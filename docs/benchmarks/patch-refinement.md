# Patch mesh and model sensitivity

[Back to the patch benchmark](patch.md) · [Download the study record](data/patch/study/study.json)

![S11 versus frequency for four openEMS mesh refinements and the HFSS reference](figures/patch-refinement.png)

The final two meshes moved resonance by **10 MHz (0.418%)** and changed S11 at
2.45 GHz by **0.79 dB**. Both changes are within the study's thresholds of 0.5%
and 1 dB. The finest run still resonates **76 MHz below** the archived HFSS
result and misses the −10 dB target at 2.45 GHz.

## Mesh series

These runs hold geometry, materials, feed definition and boundaries fixed. The maximum
mesh spacing parameter is the only change.

| Maximum cell | FDTD cells | Resonance | S11 at 2.45 GHz | Data |
|---|---:|---:|---:|---|
| 4 mm baseline | 117,351 | 2.275 GHz | −1.72 dB | [Trace](data/patch/openems.s1p) |
| 3 mm | 225,351 | 2.325 GHz | −2.80 dB | [Trace](data/patch/study/mesh3/openems.s1p) |
| 2.5 mm | 354,825 | 2.360 GHz | −4.50 dB | [Trace](data/patch/study/mesh2p5/openems.s1p) |
| 2 mm | 655,086 | 2.385 GHz | −6.71 dB | [Trace](data/patch/study/mesh2/openems.s1p) |
| 1.75 mm | 955,189 | 2.395 GHz | −7.50 dB | [Trace](data/patch/study/mesh1p75/openems.s1p) |

## Model sensitivity at the baseline mesh

Each run changes one setting relative to the 4 mm baseline.

| Change | Resonance shift | S11 at 2.45 GHz | Data |
|---|---:|---:|---|
| Air margin 65 → 80 mm | 0 MHz at 5 MHz sweep resolution | −1.73 dB | [Trace](data/patch/study/boundary/openems.s1p) |
| Feed vertical mesh divisions 2 → 4 | +5 MHz | −1.70 dB | [Trace](data/patch/study/feed/openems.s1p) |
| PEC → finite-conductivity sheet | 0 MHz at 5 MHz sweep resolution | −1.78 dB | [Trace](data/patch/study/copper/openems.s1p) |
| Relative permittivity 4.40 → 4.25 | +40 MHz | −2.38 dB | [Trace](data/patch/study/material/openems.s1p) |

The largest observed change came from mesh refinement. The material sweep also moved
resonance substantially, so use laminate-specific Dk when it is available. The
feed experiment checks vertical discretization of the same lumped feed. Port
equivalence between the solvers and calibration to a physical board remain open.
The mesh thresholds measure numerical stability at the two tested resolutions.

## Reproduce the study

On Windows with Python 3.13 x64, run from the checkout:

```powershell
.\scripts\test-openems.ps1 -Study -Output patch-study
```

For an environment with working openEMS and CSXCAD Python bindings:

```sh
python scripts/openems_study.py docs/benchmarks/data/patch/design.json patch-study
```

The solver budget is 30 minutes. The eight published cases used approximately
8 minutes of solver time on an AMD Ryzen 7 7840HS with four threads. Each run hit
the configured energy stopping criterion. Dispatch the **openEMS benchmark**
GitHub workflow with `study` enabled to obtain model XML, Touchstone and logs.
