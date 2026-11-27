# Antenna types reference: principle, expected characteristics, simulation recipe

Research compiled November 2026 for the [roadmap](roadmap.md). Equations are standard textbook
forms; coefficients marked † should be checked against the cited edition before they are
hard-coded. DOIs listed were confirmed by Crossref or the publisher page unless marked
"unverified". IEEE Xplore pages could not be fetched directly, so some entries rely on
abstracts and reference lists. Values without a citation are engineering rules of thumb.

Abbreviations: B4 = Balanis, *Antenna Theory*, 4th ed., Wiley 2016. Garg = Garg, Bhartia,
Bahl, Ittipiboon, *Microstrip Antenna Design Handbook*, Artech House 2001. Student column:
Y fits in about 64k tetrahedra, M marginal (needs symmetry or reduction), N not realistic.

## 0. Rules shared by all types

| Item | Rule | Source |
|---|---|---|
| Student limits | About 64,000 volume elements, about 8,000 surface elements, 2,000 2D triangles, 4 cores, no HPC. Forum statements by Ansys staff, not an official table | [Ansys forum](https://innovationspace.ansys.com/forum/forums/topic/hfss-frequently-goes-to-not-responding-student-version-limits/), [cores](https://innovationspace.ansys.com/forum/forums/topic/error-insufficient-hpc-licenses-available-at-solving_student-version/) |
| Radiation (ABC) box | Convex, at least lambda/4 from the radiator at the lowest frequency | [Ansys help](https://ansyshelp.ansys.com/public/Views/Secured/Electronics/v242/en/Subsystems/HFSS/Content/HFSS/AssigningRadiationBoundaries.htm) |
| FE-BI | Can sit close to the structure (about 0.125 lambda recommended); main tool for saving mesh | [Ansys help](https://ansyshelp.ansys.com/public/Views/Secured/Electronics/v261/en/Subsystems/HFSS/Content/HFSS/BoundaryIntegralEquations.htm) |
| PML | Endfire, leaky-wave, oblique incidence | Ansys help |
| SBR+, PO, IE, CMA in Student | Unverified; treat large reflectors and lenses as infeasible | [forum](https://innovationspace.ansys.com/forum/forums/topic/hfss-sbr/) |
| Symmetry | Perfect E where E is normal to the plane, Perfect H where E is tangential; set port impedance multiplier; never for CP, asymmetric feeds or cross-pol | Ansys help |
| Ports | Lumped for printed gaps, wave port for coax, waveguide, SIW and microstrip edges, Floquet for periodic cells | Ansys help |
| Sweep | Narrowband: solve at f0, Fast or Interpolating. Wideband: solve at f_high or multi-frequency, Interpolating. Delta S at most 0.02 | [Ansys help](https://ansyshelp.ansys.com/public/Views/Secured/Electronics/v251/en/Subsystems/HFSS/Content/HFSS/SettingtheMaximumDeltaSPerPass.htm) |
| Mesh savings | 2D sheet conductors, symmetry, 6 to 8 segment via polygons, capped adaptive passes | Practice |

## 1. Wire antennas

| Type | Principle | Sizing | Expected | HFSS recipe | Student | Source |
|---|---|---|---|---|---|---|
| Half-wave dipole | Standing wave on two lambda/4 arms | L about 0.47 to 0.48 lambda, R_in about 73 ohm | 2.15 dBi, linear, omni, BW 5 to 15 %, eff above 95 % | Lumped port in gap, ABC lambda/4, quarter model by symmetry | Y | B4 ch4 |
| Folded dipole | Antiphase line currents step up impedance | Z_in about 4 x 73 = 292 ohm | As dipole, slightly wider BW | 300 ohm lumped port or balun | Y | B4 ch9 |
| Quarter-wave monopole | Image of dipole in ground | h about 0.24 lambda, R_in about 36.5 ohm | 5.16 dBi infinite ground, 2 to 3 dBi finite | Coax wave port under ground, ground at least lambda/2 | Y | B4 ch4 |
| Small loop | Magnetic dipole | C below lambda/10, R_r = 20 pi^2 (C/lambda)^4 | 1.76 dBi directivity, efficiency often below 10 % | Finite conductivity mandatory | Y | B4 ch5 |
| Resonant loop | Full-wave current loop | C about lambda, R_in about 100 ohm† | 3 to 3.5 dBi, max on axis | Lumped port, one symmetry plane | Y | B4 ch5 |
| Normal-mode helix | Dipole plus loop | AR = 2 S lambda/(pi D)^2 | Omni, narrow BW, low efficiency | No symmetry | Y | B4 ch10, Kraus |
| Axial-mode helix | Travelling wave, endfire CP | C about lambda, pitch 12 to 14 deg, D about 15 (C/lambda)^2 N S/lambda, R_in about 140 C/lambda | 10 to 15 dBi, CP, about 1.7:1 BW | Coax wave port, ground at least 0.75 lambda, PML endfire | Y up to N=8, M above | Kraus and Marhefka 2002 |
| Yagi-Uda | Parasitic phasing by coupling | Driven 0.45 to 0.49 lambda, reflector 0.5 lambda, directors 0.38 to 0.45 lambda at 0.2 to 0.35 lambda | 7 dBi (3 el.) to 15 dBi, endfire, BW 2 to 10 % | Quarter model by symmetry | Y up to 6 el. | [NBS TN 688](https://nvlpubs.nist.gov/nistpubs/Legacy/TN/nbstechnicalnote688.pdf) |
| LPDA | Active region moves with frequency | tau, sigma, cot alpha = 4 sigma/(1 - tau), N = 1 + ln(B B_ar)/ln(1/tau) | 6.5 to 10.5 dBi, up to 10:1 BW | Solve at f_high, Interpolating | M to N above 3:1 | Carrel 1961, [DTIC](https://apps.dtic.mil/sti/tr/pdf/AD0264558.pdf) |
| Biconical | Radial line from two cones | Z_in = 120 ln cot(alpha/2) | 2 to 4 dBi, omni, multi-octave | Lumped port at apex | Y | B4 ch9 |
| Discone | Cone against disk | Slant about lambda_low/4, disk about 0.7 x cone base† | 0 to 3 dBi, omni, up to 10:1 | Coax wave port | Y | B4 ch9 |

## 2. Printed resonant antennas

Rectangular patch (TM10): `W = c/(2 f0) sqrt(2/(er+1))`;
`e_eff = (er+1)/2 + (er-1)/2 (1 + 12 h/W)^-1/2`;
`dL = 0.412 h (e_eff+0.3)(W/h+0.264)/((e_eff-0.258)(W/h+0.8))`;
`L = c/(2 f0 sqrt(e_eff)) - 2 dL`; inset `R(y) = R_edge cos^2(pi y/L)`.
Circular patch: `a = F/{1 + (2h/(pi er F))[ln(pi F/2h) + 1.7726]}^1/2`, `F = 8.791e9/(f0 sqrt(er))` (cm).

| Type | Principle | Expected | HFSS recipe | Student | Source |
|---|---|---|---|---|---|
| Rectangular patch | lambda_g/2 cavity, two radiating edges | BW 1 to 5 % (thin FR-4) to 8 % (foam), 5 to 8 dBi, broadside | Lumped or wave port, ABC lambda/4, Perfect H on E-plane mid-line, Fast sweep | Y | B4 ch14 |
| Circular patch | TM11 cavity | As rectangular, slightly smaller | As above | Y | B4 ch14 |
| Triangular patch | TM10 of equilateral cavity, f = 2c/(3a sqrt(er)) sqrt(m^2+mn+n^2) | 1 to 3 % BW, about 6 dBi | One symmetry plane | Y | Garg |
| Stacked patch | Two coupled resonators | 10 to 30 % BW, 7 to 9 dBi | Probe or aperture feed, Interpolating | Y | Garg |
| U-slot patch | Slot adds a second resonance on thick substrate | 10 to 40 % BW, 7 to 8 dBi | Coax wave port | Y | Huynh and Lee, Electron. Lett. 1995 |
| E-shaped patch | Two slots, second current path | About 30 % BW | As U-slot | Y | Yang et al., IEEE TAP 49(7) 2001, doi:10.1109/8.933489 |
| Aperture-coupled patch | Slot in ground couples line to patch | 5 to 20 % BW, low cross-pol, back lobe | Air box on both sides | Y | Pozar 1985, [review](http://www.ecs.umass.edu/ece/pozar/aperture.pdf) |
| Proximity-coupled patch | Buried line couples capacitively | Up to about 13 % BW† | Wave port on buried line | Y | Pozar and Kaufman 1987 |
| Shorted quarter-wave patch | Short at field null halves the cavity | 1 to 3 % BW, 2 to 5 dBi | Mesh short wall | Y | Garg |
| PIFA | Shorted patch with narrow short | 5 to 10 % BW, 1 to 4 dBi, ground is part of antenna | No symmetry, chassis about 0.4 to 0.5 lambda | Y | Taga and Tsunekawa, IEEE JSAC 1987 |
| IFA | lambda/4 arm plus short | 3 to 10 % BW, 0 to 3 dBi | Lumped port | Y | B4 ch14 |
| Printed dipole | Dipole with integrated balun | 10 to 20 % BW, about 2 dBi | Lumped or wave port | Y | B4 ch14 |
| Microstrip-fed slot | Babinet complement, Z_slot Z_dip = eta^2/4 | 5 to 20 % BW, bidirectional | Box on both sides | Y | B4 ch12 |
| CPW-fed slot / CPW monopole | CPW couples to slot or strip | 10 to 40 % slot, above 100 % disc | CPW wave or lumped port | Y | Simons 2001 |

## 3. Aperture, dielectric, SIW and leaky-wave

| Type | Principle and sizing | Expected | HFSS recipe | Student | Source |
|---|---|---|---|---|---|
| Open-ended waveguide | TE10 aperture, a about 0.7 lambda | 5 to 7 dBi | Wave port at back, quarter model | Y | B4 ch12 |
| Pyramidal horn | Optimum A = sqrt(3 lambda rho2), B = sqrt(2 lambda rho1), G about 0.51 x 4 pi A B/lambda^2 | 10 to 25 dBi | Wave port at throat, two symmetry planes, FE-BI | Y up to about 15 dBi | B4 ch13 |
| Conical horn | d = sqrt(3 lambda l), aperture efficiency about 0.52 | 10 to 22 dBi | Circular wave port | Y up to about 15 dBi | B4 ch13 |
| Corrugated horn | lambda/4 corrugations, HE11 mode | 12 to 25 dBi, cross-pol below -30 dB | Thin slots inflate mesh | N | Clarricoats and Olver 1984 |
| Parabolic reflector | G = e_ap (pi D/lambda)^2, F/D 0.3 to 0.6, -10 dB edge taper | 25 to 50 dBi | Needs SBR+ or PO for D above 3 lambda | N | B4 ch15 |
| Dielectric lens | Hyperbolic, e = n = sqrt(er) | 15 to 35 dBi | Mesh scales with (D/lambda)^3 er^1.5 | N above about 3 lambda | Kraus |
| Cylindrical DRA | HE11d broadside, TE01d/TM01d monopole-like; HE11d f = 6.324c/(2 pi a sqrt(er+2)) [0.27 + 0.36 a/2h + 0.02 (a/2h)^2]† | 5 to 15 % BW, 5 to 7 dBi, efficiency above 90 % | Mesh DR at lambda_d/10 | Y | Long et al., IEEE TAP 1983, doi:10.1109/TAP.1983.1143080 |
| Rectangular DRA | TEy111, dielectric waveguide model | As cylindrical | As cylindrical | Y | Mongia and Bhartia 1994 |
| SIW slot array | a_eff = a - d^2/(0.95 p), d below lambda_g/5, p at most 2d, slots lambda_g/2 apart | 2 to 6 % BW, 4x4 about 15 to 18 dBi | PEC wall approximation for pre-design | Y one row, N for 4x4 | Yan et al., IEEE MWCL 2004 |
| SIW H-plane horn | Flared SIW with dielectric transition | 6 to 12 dBi endfire | PML on endfire face | Y | IEEE TAP 2014, Xplore 6891293 |
| Uniform leaky-wave | sin theta = beta/k0, 90 % radiated at L/lambda0 about 0.18/(alpha/k0) | Frequency-scanned fan beam, 10 to 20 dBi | Wave ports both ends, PML, unit section first | M | Jackson, Caloz, Itoh, Proc. IEEE 2012 |
| Periodic and CRLH leaky-wave | n = -1 harmonic; CRLH balanced when L_R C_L = L_L C_R | Backfire to endfire scan | Eigenmode unit cell then finite line (N up to about 12) | Y/M | Liu, Caloz, Itoh 2002 |

## 4. UWB, CP, multiband

| Type | Principle | Expected | Validate | HFSS recipe | Student | Recent paper |
|---|---|---|---|---|---|---|
| Printed UWB monopole | Overlapping resonances over partial ground | 3.1 to 10.6 GHz, 2 to 6 dBi | S11, gain vs f, group delay, fidelity factor | Interpolating 2 to 12 GHz | Y | |
| Vivaldi (AVA, BAVA) | Exponential taper, endfire travelling wave | Up to 10:1, 5 to 12 dBi | Endfire gain, cross-pol, phase centre | Large endfire box | M | Chou and Lin, IEEE Access 2022, doi:10.1109/ACCESS.2022.3206914 |
| Band-notched UWB | Slot, SRR, EBG resonators at notch | 1 to 3 notches | VSWR above 2 and gain dip above 10 dB at notch | Fine sweep per notch | Y | Abbas et al., IEEE Access 2021, doi:10.1109/ACCESS.2020.3047401 |
| Single-feed CP patch | Two orthogonal modes in quadrature | AR BW 1 to 3 %, 5 to 8 dBic | AR at most 3 dB, RHCP and LHCP gain | No symmetry, CP far-field basis | Y | |
| Crossed dipole | Quadrature feed, reflector | Up to 50 to 100 % AR BW | AR vs angle | Reflector inside box | Y/M | He et al., IEEE AWPL 2021, doi:10.1109/LAWP.2021.3107218 |
| Spiral | Frequency-independent active ring | Up to 9:1, 3 to 6 dBic | AR, gain flatness | Ideal lumped port then real balun | M | Roy et al., IEEE AWPL 2022, doi:10.1109/LAWP.2022.3169274 |
| Quadrifilar helix | 4 arms at 0/90/180/270 deg | 2 to 4 dBic, GNSS | AR at low elevation | 4 phased lumped ports | Y/M | Yuan et al., IEEE AWPL 2021, doi:10.1109/LAWP.2021.3050601 |
| Sequential rotation | Rotated elements cancel AR error | 2 to 5x AR BW | Array AR | 4-port phased | M | |
| Fractal, meander | Self-similar or folded length | 20 to 40 % smaller, low efficiency | Efficiency always | Sheet conductors | Y | |
| CSRR/SRR, ZOR/CRLH | Sub-wavelength resonance, beta = 0 | Very small, narrow BW | Dispersion diagram, efficiency | Eigenmode unit cell then driven | Y | Zhang et al., IEEE AP Mag. 2023, doi:10.1109/MAP.2022.3201194 |

## 5. MIMO

Decoupling: neutralisation line, DGS, EBG, decoupling surface, parasitic elements, CMA feed
placement. Metrics (2-port; S-parameter forms assume a lossless antenna, prefer far-field ECC):

| Metric | Formula | Target |
|---|---|---|
| ECC (S) | \|S11* S12 + S21* S22\|^2 / ((1 - \|S11\|^2 - \|S21\|^2)(1 - \|S22\|^2 - \|S12\|^2)) | below 0.5, good below 0.05 |
| ECC (far field) | \|integral F1 . F2* dOmega\|^2 / (integral \|F1\|^2 integral \|F2\|^2) | same |
| Diversity gain | 10 sqrt(1 - ECC^2) (state the variant) | about 10 dB |
| TARC | sqrt(\|S11 + S12 e^jt\|^2 + \|S21 + S22 e^jt\|^2)/sqrt(2) over t | below -10 dB |
| CCL | -log2 det(Psi_R) | below 0.4 b/s/Hz |
| MEG | 0.5 (1 - sum_j \|S_ij\|^2) simplified | about -3 dB, difference below 3 dB |

HFSS: one port per element, far field per port via Edit Sources or PyAEDT, ECC integrated
in Python. Student: Y for 2 to 4 ports. Review: Ramos et al., IEEE Access 2023,
doi:10.1109/ACCESS.2023.3343107.

## 6. Arrays and periodic structures

| Topic | Key point | HFSS approach | Student |
|---|---|---|---|
| Linear and planar arrays | No grating lobes when d/lambda below 1/(1 + \|sin theta_max\|) | Finite array or element pattern x array factor | M (2x2, 4x1 Y) |
| Unit cell | Master/slave boundaries carry scan phase, Floquet port on top | Gives active reflection coefficient vs scan | Y |
| Active reflection (finite) | Gamma_m = sum_n S_mn a_n/a_m | Post-process .sNp | Y |
| Scan blindness | Floquet mode couples to surface wave, \|Gamma_act\| near 1 | Fine scan sweep | Y |
| Tightly coupled array | Capacitive coupling, 5:1 BW at below lambda/10 profile | Unit cell with balun | Y/M |
| Butler matrix | N x N passive beamformer | Circuit wave ports | Y |

Papers: Sun et al., IEEE TAP 2023, doi:10.1109/TAP.2023.3249342 (TCDA); Shallah et al.,
IEEE Access 2022, doi:10.1109/ACCESS.2022.3199739 (Butler survey);
[Ansys Floquet ports](https://ansyshelp.ansys.com/public/Views/Secured/Electronics/v261/en/Subsystems/HFSS/Subsystems/HFSS%20Floquet%20Ports/Content/Introduction.htm).

## 7. mmWave, metasurface, reconfigurable, fluid antennas

| Type | Principle | Validate | HFSS approach | Student | Paper |
|---|---|---|---|---|---|
| AiP 28/39 GHz | Patch arrays in package build-up | 10 to 20 % BW, scan | Coax-via ports, via fences, unit cell | Y element, M module | Gu et al., IEEE JMW 2021, doi:10.1109/JMW.2020.3032891 |
| D-band / on-chip | Antennas on lossy Si, lenses or DRA to boost gain | Efficiency | Accurate metal thickness, GSG pad port | Y | de Kok et al., IEEE OJAP 2021, doi:10.1109/OJAP.2021.3089052 |
| Metasurface patch | Slot-fed periodic patches, several modes | 20 to 50 % BW | Full 4x4 or 5x5 model | Y | Wang et al., IEEE TAP 2020, doi:10.1109/TAP.2020.2969246 |
| Reflectarray, transmitarray | Cell phase compensates feed path | Phase S-curve, aperture efficiency | Floquet unit cell over size and angle | Y cell, N aperture | Joy et al., IEEE Access 2024, doi:10.1109/ACCESS.2024.3380358 |
| RIS | 1-bit cells switched by PIN or varactor | 180 deg +/- 20 deg phase difference | Floquet cell plus lumped RLC per state | Y | Gros et al., IEEE OJ-COMS 2021, doi:10.1109/OJCOMS.2021.3076271 |
| Reconfigurable | PIN (on: R 1 to 5 ohm, L 0.1 to 0.5 nH; off: C 0.02 to 0.2 pF), varactor, MEMS, liquid metal | Each state | Lumped RLC boundary on a gap sheet, bias chokes as lumped L | Y | Ding et al., IEEE TAP 2019, doi:10.1109/TAP.2019.2920282 |
| Fluid / movable antennas | Element position switched among N ports for spatial diversity | Port correlation, efficiency | Parametric positions or switches, export per-port patterns | Y/M | Wong et al., IEEE TWC 2021, doi:10.1109/TWC.2020.3037595; New et al., IEEE COMST 2025, doi:10.1109/COMST.2024.3498855 |

## 8. Application-specific

| Type | Validate | HFSS approach | Student | Paper |
|---|---|---|---|---|
| Wearable / textile | On-body detuning, bending, SAR 1.6 W/kg (1 g) or 2 W/kg (10 g) | Layered skin/fat/muscle block, mass density for SAR, cylindrical bend | Y/M | Ali et al., IEEE Access 2023, doi:10.1109/ACCESS.2023.3243292 |
| Implantable | S11 in tissue, gain -20 to -40 dBi, SAR, link budget | Antenna in muscle cube | M | Basir et al., IEEE AP Mag. 2023, doi:10.1109/MAP.2023.3301398 |
| Transparent | Efficiency vs sheet resistance | Impedance boundary in ohm/sq | Y | Kim et al., IEEE TAP 2022, doi:10.1109/TAP.2022.3161495 |
| Flexible | Shift under bending | Parametric bend | Y | |
| RFID UHF / NFC | UHF: conjugate match to chip. NFC: L, Q, k | Complex port reference; NFC at low frequency or Q3D | Y | ST AN2972, NXP AN13219 |
| Filtenna | Flat in-band realized gain, sharp skirts | Fine sweep, realized gain vs f | Y | Hong et al., IEEE OJAP 2024, doi:10.1109/OJAP.2023.3342468 |
| Rectenna | RF-DC efficiency (circuit) | HFSS antenna, harmonic balance elsewhere | Y | Wagih et al., IEEE AP Mag. 2020, doi:10.1109/MAP.2020.3012872 |
| CubeSat | AR, gain with satellite body | Antenna on 1U body | Y/M | Abulgasem et al., IEEE Access 2021, doi:10.1109/ACCESS.2021.3066632 |

## 9. Pixel and topology-optimised antennas

How it works: a design region is split into an N x M binary grid (metal or empty), on the
radiator, ground or a parasitic layer, sometimes multilayer. Reconfigurable pixel antennas
instead switch RF links between neighbouring pixels.

Corner contacts: a diagonal single-point junction is an open circuit in MoM and a short in
FEM/FDTD, and tiny changes flip the result (Thiel et al., arXiv:1504.05944). Fixes used:
pixel overlap (0.25 mm in Yun et al.), cross-shaped shifted pixels (Mair et al., Electronics
2020), connectivity to the feed as a hard constraint (Rather et al.), minimum-feature filters
in density methods (Lu et al.).

| Method | Representative work | Cost | Note |
|---|---|---|---|
| Binary GA with multiport model | Song and Murch, IEEE TAP 62(2) 2014 | 1 multiport solve | Switch-based pixels only |
| BPSO | Ghadimi et al., IEEE AWPL 2020 (decoupling); Ullah et al., IEEE IoT J 2023 | Hours to days | Sensitive to tuning |
| SEBO | Shen et al., IEEE TAP 2017 | Cheap with multiport | Local optima |
| Surrogate-assisted EA | Fu et al., IEEE TAP 70(7) 2022; Wu, Liu et al., DC-SADEA, IEEE TAP 2025 (over 2000 pixels) | Hundreds to low thousands | Best for high resolution |
| Bayesian optimisation | IEEE OJAP 2026, doi:10.1109/OJAP.2026.3741866 (authors unverified) | Fewest solves, Pareto | Hard above 100 bits |
| CNN surrogate plus search | Chen et al., Electronics 2025 (150k sims, 10x10); Wang et al., IEEE AWPL 2024 | 10^4 to 10^5 sims upfront | Not feasible on Student |
| Tandem NN / VAE | Gupta et al., IEEE TAP 71(8) 2023, doi:10.1109/TAP.2023.3276524; Gupta and Khankhoje, IEEE JMMCT 2024, doi:10.1109/JMMCT.2024.3509773 | 10^5 dataset, transfer learning cuts 88 % | One-shot inverse |
| Diffusion / autoregressive | Pang et al., IEEE AWPL 2025 | Large dataset | Several solutions per target |
| Reinforcement learning | Dou et al., IEEE AWPL 2026 | Surrogate-backed hours | Immature |
| Density topology (SIMP, adjoint) | Hassan, Wadbro, Berggren, IEEE TAP 2014 | About 4 solves per iteration | Needs adjoint solver, not HFSS Student |

Reported results: dual-band 5.8/6.8 GHz on RO4350B (Yun et al.), 24.5 % and 32.5 % measured
bandwidth (Wang et al. 2024), over 34 dB MIMO isolation (arXiv:2407.14760), 22 to 30 GHz
mmWave (Rather et al.), pixel rectenna at 67 % RF-DC efficiency (arXiv:2407.14763).
Asymmetric layouts can raise cross-pol; mirror symmetry and differential feed fix it.

## 10. Design methods and metric vocabulary

- **Characteristic mode analysis**: modal significance and characteristic angle guide feed
  placement and MIMO orthogonality. Reviews: Elias et al., IEEE Access 2021,
  doi:10.1109/ACCESS.2021.3095422; Capek and Schab, IEEE AP Mag. 2022,
  doi:10.1109/MAP.2021.3127527. HFSS Student availability unverified.
- **ML-assisted design**: Sarker et al., IEEE Access 2023, doi:10.1109/ACCESS.2023.3317371;
  Goudos et al., IEEE Commun. Mag. 2022, doi:10.1109/MCOM.006.2200124.
- **Metric names (IEEE Std 145-2013, paraphrased, check against the standard)**:
  directivity (excludes losses and mismatch); gain = radiation efficiency x directivity
  (accepted power); realized gain = (1 - \|Gamma\|^2) x gain (incident power); partial gain
  per polarisation; radiation efficiency = P_rad/P_accepted; total efficiency includes
  mismatch; axial ratio in dB with stated threshold; bandwidth always with its criterion.
- **Measurement**: IEEE Std 149-2021 for pattern, gain and efficiency procedure.

## 11. Tooling landscape

| Tool | Version (Nov 2026) | Relevance |
|---|---|---|
| PyAEDT | 1.10.0, Python 3.10+ | Ports, Floquet, lattice pairs, PML/FE-BI open region, infinite sphere, FFD export, SAR setup |
| ansys-aedt-toolkits-antenna | 0.9.1, MIT, AEDT 2025 R1+ | Bowtie, spiral, dipole, helix, horn, LPDA, monopole, patch, PIFA, slot, Vivaldi, waveguide, Yagi; Student support unverified |
| openEMS | 0.37.0, GPL | FDTD with Python API and NF2FF; best free second engine |
| Palace | 0.20.0, Apache-2.0 | FEM, JSON config plus Gmsh mesh, Linux |
| PyNEC / necpp | 2.4.1, GPL | Wire MoM fast path |
| MEEP, gprMax, Elmer, scuff-em | | Weak fit for PCB antennas |
| Optuna | 5.1.0, MIT | TPE, CMA-ES, NSGA-II, persistent studies |
| Ax / BoTorch | 1.3.1 / 0.18.1 | GP Bayesian, multi-objective |
| pymoo | 0.6.2 | NSGA-II/III, MOEA/D |
| scikit-rf | 2.2.0, BSD | Touchstone, time gating, measured vs simulated |
| MATLAB Antenna Toolbox | | Feature benchmark: catalog, `design()`, CMA, arrays, PCB stack, Gerber |
| Competing open projects | | hfss-mcp, ansys-aedt-mcp, AedtCopilot, microsoft/AutoRF, LADS/LEAM (arXiv 2504.18271) |

Fab norms: JLCPCB minimum 3/3 mil (4 mil recommended), PCBWay 3 mil minimum (6 mil
recommended). Default profile 0.15 mm trace and space, 0.3 mm to edge, 0.3 mm drill.
Gerber X2 attributes with Excellon drill and outline; IPC-2581 and ODB++ optional.
