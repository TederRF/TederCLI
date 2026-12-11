# antenna-cli roadmap: general antenna design and validation CLI

Status: proposal, November 2026. Scope: general antenna types. The octopus antenna research in
the parent workspace is a separate project and is out of scope here.

## Current status (December 2026)

Validated with real HFSS Student solves through the CLI:

| Family | Result |
|---|---|
| patch-rect | Tuned, 2.471 GHz, -13.81 dB, 56 MHz, 4 iterations |
| patch-shorted | Passed, 2.45 GHz, -16.13 dB, 42 MHz, 1 iteration (after fixing the inset model) |
| patch-u-slot | Tuned, 2.45 GHz, -17.12 dB, 49 MHz, 6 iterations |
| patch-triangular | Not accepted: unstable resonance (2.07 to 3.43 GHz across iterations) |
| patch-e-shaped | Not accepted: starts at -13.98 dB at 2.359 GHz with a spurious mode at 1.77 GHz; scale search ran to 0.59 without finding a matched 2.45 GHz point |
| monopole-disc-uwb-notched | Removed: no measurable notch in HFSS |

Missing validation layers (the biggest gap between "it simulates" and "trust it"):

1. No convergence gate: a run with `converged_delta_s = 0.065` against a 0.01 target is
   still reported as passed.
2. No physics sanity or type-expected-range check (gain vs realized gain, efficiency bounds,
   expected gain range per KB type).
3. No `antenna validate` command: the four gates in this roadmap exist only as prose.
4. No run manifest (tool/AEDT/PyAEDT versions, IR hash, materials, seed) and no
   simulated-vs-measured comparison (VNA `.s1p`).
5. No tolerance/yield study.
6. `antenna tune` never requests far-field data, so `gain_min_dbi` can never pass during
   tuning; only an explicit `--farfield` solve fills gain and efficiency.
7. `patch-triangular` and `patch-e-shaped` need better starting designs (or removal).

Companion document: [antenna-types-reference.md](antenna-types-reference.md) holds the
researched catalogue (principle, sizing, expected characteristics, HFSS recipe, Student
feasibility and IEEE sources for each type).

## 1. Where the project is today

Working (0.1.0.dev0, 198 of 202 tests pass, 91 % coverage):

- JSON CLI and MCP server (about 30 tools), stable exit codes.
- 15 geometry families: rect and circular patch, printed monopole, slot, printed dipole,
  bowtie, antipodal Vivaldi, disc UWB monopole, Sierpinski, printed IFA, meander, truncated
  corner CP patch, and three image-based families. Plugin entry points for new families.
- Knowledge base: 18 types, 8 feeds, 15 techniques, 6 substrates, with textbook citations.
- Recommender, analytic synthesis, DRC, Student mesh-budget estimator.
- HFSS engine with process-isolated solves, error classification, session ownership.
- Job queue, run store, 2-knob tuning loop (`scale`, `match`), plots, Gerber/DXF export.

Gaps that block a professional release:

| Gap | Effect |
|---|---|
| No git commits | Work can be lost; nothing to release or review |
| CI red: 4 failing tests, 1 mypy error, missing `docs/exit-codes.md` | Contributors cannot trust main |
| Geometry is HFSS-specific | No second solver, no cross-validation, CI cannot run real physics |
| KB has qualitative classes only (`narrow`, `medium`) | Results cannot be checked against expected numbers |
| Only printed planar types | No wire, aperture, DRA, SIW, array, metasurface, reconfigurable, MIMO, pixel |
| Tuning is 2 knobs | Cannot optimise real designs with 5 to 50 parameters or binary pixel grids |
| Validation stops at S11 pass/fail | No convergence proof, no physics sanity, no tolerance yield, no measurement comparison |
| Far-field metrics not standardised | Gain vs realized gain, radiation vs total efficiency can be mixed up |

## 2. Product goal

One open-source CLI where an engineer states a requirement, gets a guided choice of antenna
type, a sized starting design, a simulation set up correctly for that type, an optimised
result, and a validation report that says how far to trust it. Every step works headless
(JSON, MCP for agents) and every result is reproducible from its manifest.

Design principles:

1. **Physics first, then simulation.** Closed-form sizing and expected ranges come before any
   solve. A result far outside its type's expected range is flagged, not celebrated.
2. **Every type is a complete pack.** A type is not supported until it has sizing, geometry,
   a simulation recipe, a validation rubric and a golden test.
3. **Engine neutral.** Geometry is described once and compiled to HFSS, openEMS or NEC.
4. **Honest verdicts.** Report what was proven (converged, cross-checked, measured) and what
   was not.
5. **Student first, license aware.** Every recipe states whether it fits HFSS Student
   (64k volume elements, about 8k surface elements, 4 cores) and how it was reduced to fit.

## 3. Architecture

```
            requirement (antenna.yaml)
                     |
   guide/recommend --+-- KB: types, feeds, substrates, techniques, expected ranges
                     |
              synth (closed form)
                     |
          Geometry IR (engine neutral)  <-- families, pixel grid, image trace, DXF/Gerber import
                     |
     +---------------+---------------+-----------+
   HFSS adapter   openEMS adapter   NEC adapter  preview/fab export
     |               |               |
   SimRecipe (ports, boundaries, symmetry, sweep, mesh seeds, convergence)
     |
   job queue -> run store (manifest, Touchstone, FFD, convergence log)
     |
   metrics (IEEE 145 names) -> validation gates -> optimiser -> report
```

### 3.1 Type pack (the unit of support)

Each antenna type ships as one plugin with six parts:

| Part | Content |
|---|---|
| `kb` entry | Principle, equations, numeric expected ranges (gain, bandwidth, efficiency, size), polarisation, pattern, references with DOI and a `verified` flag |
| `synth` | Closed-form sizing from spec and substrate (e.g. patch W/L, DRA HE11d, LPDA tau/sigma, helix C = lambda) |
| `geometry` | Parametric builder that emits Geometry IR, with named design variables and bounds |
| `recipe` | Excitation, boundary, air-box rule, symmetry, solution frequency, sweep, mesh operations, Student feasibility and reduction strategy |
| `rubric` | Metrics to compute and acceptance checks against expected ranges |
| `tests` | Unit tests for synthesis and geometry, one golden result per engine |

### 3.2 Geometry IR

A versioned JSON schema: layer stack (materials, thickness), 2D polygons per layer, 3D
primitives (cylinders, boxes, wires, sweeps), vias, ports (lumped, wave, coax, Floquet),
lumped RLC elements (for switches, diodes, chip impedance), periodic boundaries, symmetry
planes, and named variables. Adapters compile it to each engine. DRC, mesh estimation,
preview and fabrication export read the IR instead of family-specific code.

### 3.3 Engines

| Engine | Role | License handling |
|---|---|---|
| HFSS via PyAEDT (pin a minor version) | Reference FEM solver | User-licensed, never distributed |
| openEMS (FDTD, Python API) | Free second solver, cross-check, CI physics tests | GPL: run as a separate process, optional extra |
| NEC2 via PyNEC (wire MoM) | Fast path for wire antennas | GPL: separate process, optional extra |
| Palace (AWS, FEM) | Optional open FEM backend, Linux | Apache-2.0 |
| fake | Unit tests and demos | Labelled `engine: fake` everywhere |

## 4. Antenna coverage plan

Tiers are ordered by value and HFSS Student feasibility. Details per type are in the
reference document.

| Tier | Types | Notes |
|---|---|---|
| **T1 printed, Student-friendly** (extend what exists) | Triangular patch, stacked patch, U-slot and E-shaped patch, aperture-coupled and proximity-coupled patch, shorted quarter-wave patch, PIFA, CPW-fed slot, CPW monopole, printed quasi-Yagi, printed LPDA, band-notched UWB, filtenna, UHF RFID tag (complex chip impedance) | Mostly lumped/wave port, radiation box at lambda/4, Fast or Interpolating sweep |
| **T2 CP and multiband** | Crossed dipole, Archimedean and equiangular spiral, quadrifilar helix, sequential-rotation 2x2, CSRR/SRR-loaded, ZOR/CRLH | Needs axial ratio, LHCP/RHCP gain; CRLH needs eigenmode dispersion |
| **T3 wire and 3D** | Half-wave and folded dipole, monopole, small and resonant loop, normal and axial-mode helix, Yagi-Uda, LPDA, biconical, discone | NEC fast path, HFSS for final; long Yagi/LPDA need FE-BI or symmetry |
| **T4 aperture and dielectric** | Open-ended waveguide, pyramidal and conical horn, SIW H-plane horn, SIW slot array (one row), cylindrical and rectangular DRA, small dielectric lens | Wave ports, symmetry planes; corrugated horn and large lenses flagged as over the Student limit |
| **T5 MIMO** | 2 and 4-port boards with neutralisation line, DGS, EBG, parasitic decoupler | ECC (S-param and far-field), DG, TARC, CCL, MEG |
| **T6 arrays and periodic** | Linear and planar patch arrays, element pattern x array factor, Floquet unit cell with scan, active reflection coefficient, scan blindness check, tightly coupled dipole cell, Butler matrix | Unit cells are the Student route to array work |
| **T7 metasurface** | Metasurface patch, reflectarray and transmitarray cell (phase S-curve), 1-bit RIS cell with diode states | Unit cell yes, full aperture over the Student limit |
| **T8 reconfigurable** | PIN, varactor, MEMS states as lumped RLC; liquid-metal states as geometry variants; pixel switch antennas | A design has named states; each state is one solve |
| **T9 application** | Wearable (tissue block, SAR, bending), implantable (muscle cube), transparent (Ohm/sq impedance sheet), flexible, mmWave AiP element, NFC coil (L, Q, k), rectenna antenna side | Phantoms and impedance boundaries in the IR |
| **T10 pixel / topology** | Binary pixel radiator, pixel ground (DGS), pixel decoupler | See section 6 |
| **Out of Student scope** | Electrically large reflectors, large lenses, full reflectarrays, holographic apertures, large arrays | Documented; supported only with a full license or an open solver |

## 5. Validation framework

Validation runs in four gates. The report lists every gate as passed, failed or not run.

**Gate 1, before simulation**
- DRC against a fab profile (default 0.15 mm trace and space, 0.3 mm to edge, 0.3 mm drill;
  JLCPCB and PCBWay profiles).
- Mesh budget against 64k volume and 8k surface elements, with the reduction applied
  (symmetry, sheet conductors, FE-BI, coarser via polygons).
- Physics sanity: the closed-form prediction for this type and size. Example: a patch whose
  L does not match `c/(2 f sqrt(eps_eff)) - 2 dL` within 10 % is rejected before solving.

**Gate 2, simulation quality**
- Adaptive convergence: max delta S at or below 0.02 for two consecutive passes, adapted at
  f_max or multi-frequency for wideband; one forced extra pass shifts f_res by under 0.5 %
  and min S11 by under 1 dB. Report when the Student cap stopped refinement.
- Energy checks: |S| at most 1 (passive), radiation efficiency at most 1, realized gain at
  most gain, directivity at least 1.5 for electrically small radiators.
- Boundary check: radiation box at least lambda/4 at the lowest frequency, or FE-BI.

**Gate 3, result against expectation**
- Metrics named per IEEE Std 145-2013: `directivity`, `gain`, `realized_gain`,
  `radiation_efficiency`, `total_efficiency`, `axial_ratio`, `bandwidth_<criterion>`,
  `hpbw`, `front_to_back`, `sll`, `xpd`. Gain and realized gain are always reported together.
- Each value is compared with the type's expected range from the KB. Out-of-range results
  are marked `physics_outlier` with the likely causes (wrong port reference, box too small,
  unconverged mesh).
- Spec acceptance: S11 or VSWR band, gain, AR band, MIMO metrics, SAR where relevant.

**Gate 4, robustness and evidence**
- Tolerance: Monte Carlo or Latin hypercube over eps_r, h, etch (about plus or minus 25 um),
  tan delta, reported as yield and P5 to P95 of f_res, through a surrogate when budget is short.
- Cross-solver: HFSS against openEMS (or NEC for wire) on f_res, -10 dB bandwidth and peak
  gain, with stated tolerances.
- Measurement: `antenna compare --measured board.s1p` with scikit-rf, optional time gating
  of the connector, reporting delta f_res, delta bandwidth and RMS dB error.
- Manifest: tool, AEDT and PyAEDT versions, license type, IR hash, materials, mesh stats,
  convergence history, seed. Touchstone and FFD files are stored with the run.

Reference benchmark suite (`antenna bench`): canonical designs with known answers (half-wave
dipole, 2.45 GHz FR-4 inset patch, openEMS and Palace tutorial patches, a published UWB
monopole). The suite runs on every engine and is the evidence that the engines are set up
correctly.

## 6. Pixel antenna design (`antenna pixel`)

Based on the literature summarised in the reference document.

- **Design region**: N x M binary grid on a radiator, ground or parasitic layer. Default 8x8
  to 12x12 cells for Student. Cells next to the feed are fixed to metal.
- **Validity filter before any solve**: keep the 4-connected component touching the feed,
  remove islands, resolve every diagonal-only contact by a bridge (overlap at least 0.2 mm) or
  removal, merge with shapely and remove slivers under the minimum gap, then DRC. Point
  contacts are never sent to a solver, because MoM treats them as open and FEM as short.
- **Geometry**: one united sheet per layer with PEC or finite-conductivity boundary; 3D copper
  only for final verification.
- **Optimisers**, in order of value under a few hundred solves: surrogate-assisted binary GA
  or BPSO with a classifier pre-filter; Bayesian optimisation with a trust region for grids
  up to about 100 bits; NSGA-II for Pareto fronts. CNN, diffusion and RL surrogates need
  10^4 to 10^5 solves and are a later option fed by the run store.
- **Fast screening**: multiport method for switch-based pixel antennas (one full-wave solve
  with internal ports, then every switch state in closed form).
- **Cache**: results keyed by the bit-string hash; coarse sweep for screening, full sweep and
  far field only for Pareto candidates.

## 7. Optimisation

- Replace the 2-knob loop with an optimiser interface backed by Optuna (TPE, CMA-ES, NSGA-II,
  persistent studies) and BoTorch/Ax for expensive multi-objective runs.
- Objectives and constraints come from the spec (S11 band, gain, size, AR, ECC).
- Multi-fidelity: closed form or NEC or coarse mesh first, full HFSS on promising points.
- Every evaluation goes to the run store, so surrogates can be trained later.
- Budget controls: number of solves, wall time, mesh cap; the best design and an honest
  verdict are always returned.

## 8. Guided CLI experience

| Command | Purpose |
|---|---|
| `antenna init` | Interactive questions (band, size, polarisation, pattern, substrate, connector, fab) that write `antenna.yaml` |
| `antenna recommend` | Ranked types with reasons, rejections and expected performance ranges |
| `antenna explain <type>` | Principle, equations, expected characteristics, simulation recipe, references |
| `antenna run` | Full pipeline from `antenna.yaml`, cached per stage so a change reruns only what depends on it |
| `antenna watch` | Re-runs DRC, synthesis and preview on file save |
| `antenna sim` / `antenna optimize` / `antenna pixel` | Solve, optimise, pixel design |
| `antenna validate` | The four gates, one report |
| `antenna compare` | Run vs run, engine vs engine, simulation vs measurement |
| `antenna bench` | Reference suite per engine |
| `antenna export fab` | Gerber X2 with drill and outline, DXF, STEP, Touchstone, FFD |
| `antenna mcp` | All of the above for agents |

## 9. Phased plan

Estimates assume one developer working part time; adjust as needed.

| Phase | Work | Exit criteria | Estimate |
|---|---|---|---|
| **0 Stabilise** | git init with a proper `.gitignore` (`.deps`, `egg-info`, `.coverage`, run folders), fix 4 failing tests and the mypy error, add `docs/exit-codes.md`, move dev copy out of OneDrive or exclude run folders | CI green on all matrix jobs, first tagged commit pushed | 1 week |
| **1 Foundations** | Geometry IR v1 and HFSS adapter, port existing 15 families to it, SimRecipe object, run manifest, IEEE 145 metric names, numeric expected ranges in KB | Existing goldens reproduce through the IR | 3 to 4 weeks |
| **2 Validation** | Gates 1 to 3, convergence report, energy checks, physics-outlier flag, `antenna validate`, `antenna bench` with the dipole and patch | Bench passes on HFSS; a deliberately wrong port is caught | 2 to 3 weeks |
| **3 Coverage T1 to T3** | Printed extensions, CP types (axial ratio), wire types with NEC adapter | Each type pack complete with golden test | 4 to 6 weeks |
| **4 Optimiser and pixel** | Optuna/BoTorch interface, multi-fidelity, `antenna pixel` with validity filter and BPSO/GA/BO | 10x10 pixel dual-band design found within 300 HFSS solves | 3 to 4 weeks |
| **5 openEMS and robustness** | openEMS adapter, cross-solver comparison, Monte Carlo yield, scikit-rf measurement compare | Bench passes on both engines within stated tolerances | 3 to 4 weeks |
| **6 Coverage T4 to T8** | Aperture, DRA, SIW, MIMO metrics, Floquet unit cells and array factor, metasurface cells, reconfigurable states | Unit-cell scan and MIMO metrics validated against published examples | 6 to 8 weeks |
| **7 Release 1.0** | Docs site (mkdocs), tutorials per tier, PyPI wheels, plugin SDK guide, governance, citation | `pip install antenna-cli` works; docs cover every shipped type | 2 weeks |
| **8 Application tier** | Wearable/implant phantoms and SAR, transparent sheets, mmWave AiP, NFC | Each with one published reference reproduced | ongoing |

## 10. Risks

| Risk | Mitigation |
|---|---|
| Student license features (Optimetrics, IE, SBR+, CMA) are not officially documented | Probe at runtime in `antenna doctor`; never depend on them; optimise outside AEDT |
| PyAEDT ships monthly with API changes | Pin a minor version, integration tests per upgrade |
| GPL engines in an Apache-2.0 project | Separate processes and optional extras; legal review before bundling |
| Literature values differ by edition or paper | Every KB number carries a source and a `verified` flag |
| Simulation-only claims | Gate 4 and the measured-data path make the evidence level explicit |
