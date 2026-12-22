"""S-parameter post-processing shared by every engine."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from ..errors import AntennaError, invalid
from ..schemas import Band, Check, Metrics, Spec, Verdict

FloatArr = NDArray[np.float64]
ComplexArr = NDArray[np.complex128]

SPURIOUS_MARGIN_GHZ = 0.02


def s11_db(s11: ComplexArr) -> FloatArr:
    return np.asarray(20 * np.log10(np.maximum(np.abs(s11), 1e-12)), dtype=np.float64)


def _bands(freq: FloatArr, db: FloatArr, threshold: float) -> list[Band]:
    below = db <= threshold
    bands: list[Band] = []
    start: int | None = None
    for i, flag in enumerate(below):
        if flag and start is None:
            start = i
        if (not flag or i == len(below) - 1) and start is not None:
            end = i if flag else i - 1
            bands.append(Band(f_low_ghz=float(freq[start]), f_high_ghz=float(freq[end])))
            start = None
    return bands


def _local_minima(db: FloatArr) -> list[int]:
    return [i for i in range(1, len(db) - 1) if db[i] < db[i - 1] and db[i] <= db[i + 1]]


def compute_metrics(
    freq_ghz: FloatArr,
    s11: ComplexArr,
    spec: Spec,
    *,
    engine: str,
    mesh_elements: int | None = None,
    delta_s: float | None = None,
    gain_dbi: float | None = None,
    efficiency: float | None = None,
    axial_ratio_db: float | None = None,
    directivity_dbi: float | None = None,
    realized_gain_dbi: float | None = None,
    total_efficiency: float | None = None,
    front_to_back_db: float | None = None,
    hpbw_e_deg: float | None = None,
    hpbw_h_deg: float | None = None,
    isolation_db: float | None = None,
    peak_sar_1g_w_kg: float | None = None,
    peak_sar_10g_w_kg: float | None = None,
) -> Metrics:
    if len(freq_ghz) < 3 or len(freq_ghz) != len(s11):
        raise invalid("S11 data needs at least 3 matching frequency points", "BAD_SPARAMS")
    db = s11_db(s11)
    i0 = int(np.argmin(db))
    f0 = float(freq_ghz[i0])
    bands = _bands(freq_ghz, db, spec.s11_max_db)
    main = next((b for b in bands if b.f_low_ghz <= f0 <= b.f_high_ghz), None)
    bandwidth = (main.f_high_ghz - main.f_low_ghz) * 1000 if main else 0.0
    spurious = [
        float(freq_ghz[i])
        for i in _local_minima(db)
        if db[i] <= spec.s11_max_db
        and i != i0
        and (
            main is None
            or not (
                main.f_low_ghz - SPURIOUS_MARGIN_GHZ
                <= freq_ghz[i]
                <= main.f_high_ghz + SPURIOUS_MARGIN_GHZ
            )
        )
    ]
    q_factor = q_bw = None
    try:
        from .antenna_q import antenna_q, q_bandwidth_mhz

        q_factor = antenna_q(freq_ghz, s11, f0)
        q_bw = q_bandwidth_mhz(q_factor, f0)
    except AntennaError:
        pass  # Q is optional; the run still has its S11 metrics
    return Metrics(
        engine=engine,
        f0_ghz=f0,
        s11_at_f0_db=float(db[i0]),
        s11_min_db=float(db.min()),
        bands_below_threshold=bands,
        bandwidth_mhz=float(bandwidth),
        gain_dbi=gain_dbi,
        efficiency=efficiency,
        spurious_resonances=spurious,
        mesh_elements=mesh_elements,
        converged_delta_s=delta_s,
        lower_edge_ghz=_lower_edge(bands, spec),
        axial_ratio_db=axial_ratio_db,
        q_factor=q_factor,
        q_bandwidth_mhz=q_bw,
        directivity_dbi=directivity_dbi,
        realized_gain_dbi=realized_gain_dbi,
        total_efficiency=total_efficiency,
        front_to_back_db=front_to_back_db,
        hpbw_e_deg=hpbw_e_deg,
        hpbw_h_deg=hpbw_h_deg,
        isolation_db=isolation_db,
        peak_sar_1g_w_kg=peak_sar_1g_w_kg,
        peak_sar_10g_w_kg=peak_sar_10g_w_kg,
    )


def _lower_edge(bands: list[Band], spec: Spec) -> float | None:
    """Lower edge of the band that best covers the requested band (widest band if none overlaps)."""
    if not bands:
        return None
    lo, hi = spec.band_ghz()
    hi = max(hi, lo * 1.001)

    def overlap(b: Band) -> float:
        return max(0.0, min(b.f_high_ghz, hi) - max(b.f_low_ghz, lo))

    best = max(bands, key=lambda b: (overlap(b), b.f_high_ghz - b.f_low_ghz))
    return float(best.f_low_ghz)


def tracked_frequency(spec: Spec, metrics: Metrics) -> float:
    """The frequency the tuner steers: resonance, or the lower band edge for wideband designs."""
    if spec.match_mode == "lower_edge" and metrics.lower_edge_ghz is not None:
        return metrics.lower_edge_ghz
    return metrics.f0_ghz


#: Largest final adaptive delta-S accepted as converged. This is the solver's own coarse target
#: (`engine.hfss.COARSE["MaxDeltaS"]`); a fine verification solve uses 0.01.
MAX_DELTA_S_COARSE = 0.03
MAX_DELTA_S_FINE = 0.01


def evaluate(
    spec: Spec,
    metrics: Metrics,
    freq_ghz: FloatArr,
    s11: ComplexArr,
    *,
    simulated: bool,
    max_delta_s: float = MAX_DELTA_S_COARSE,
) -> Verdict:
    """Compare achieved numbers with the spec. Never hides a failure.

    A simulated result whose adaptive mesh did not converge (final delta-S above `max_delta_s`)
    fails the `converged` check: the S11 curve of an unconverged mesh is not trustworthy.
    """
    db = s11_db(s11)
    checks: list[Check] = []
    convergence_note: str | None = None
    if simulated:
        ds = metrics.converged_delta_s
        if ds is None:
            convergence_note = "solver did not report delta-S: convergence is unverified"
        else:
            checks.append(
                Check(
                    name="converged",
                    passed=ds <= max_delta_s,
                    achieved=f"final delta-S {ds:.4f}",
                    required=f"<= {max_delta_s}",
                )
            )
    if spec.match_mode == "lower_edge":
        edge = metrics.lower_edge_ghz
        if edge is None:
            checks.append(
                Check(
                    name="lower_edge",
                    passed=False,
                    achieved=f"no band below {spec.s11_max_db} dB",
                    required=f"lower band edge at or below {spec.freq_ghz} GHz",
                )
            )
        else:
            # Covering more band than asked is fine; stopping short of it is not.
            ok = (
                spec.freq_ghz * (1 - 5 * spec.f0_tol_pct / 100)
                <= edge
                <= spec.freq_ghz * (1 + spec.f0_tol_pct / 100)
            )
            checks.append(
                Check(
                    name="lower_edge",
                    passed=ok,
                    achieved=f"{edge:.4f} GHz",
                    required=f"between {spec.freq_ghz * (1 - 5 * spec.f0_tol_pct / 100):.4f} and "
                    f"{spec.freq_ghz * (1 + spec.f0_tol_pct / 100):.4f} GHz",
                )
            )
    else:
        err_pct = abs(metrics.f0_ghz - spec.freq_ghz) / spec.freq_ghz * 100
        checks.append(
            Check(
                name="f0_within_tolerance",
                passed=err_pct <= spec.f0_tol_pct,
                achieved=f"{metrics.f0_ghz:.4f} GHz ({err_pct:.2f} % off)",
                required=f"within {spec.f0_tol_pct} % of {spec.freq_ghz} GHz",
            )
        )
    if spec.polarization == "circular":
        ar = metrics.axial_ratio_db
        checks.append(
            Check(
                name="axial_ratio",
                passed=ar is not None and ar <= spec.axial_ratio_max_db,
                achieved="not computed (needs a far-field solve: --farfield on the hfss engine)"
                if ar is None
                else f"{ar:.2f} dB",
                required=f"<= {spec.axial_ratio_max_db} dB at broadside",
            )
        )
    lo, hi = spec.band_ghz()
    if spec.bandwidth_mhz > 0:
        mask = (freq_ghz >= lo) & (freq_ghz <= hi)
        worst = float(db[mask].max()) if mask.any() else float("nan")
        ok = bool(mask.any() and worst <= spec.s11_max_db)
        checks.append(
            Check(
                name="s11_over_band",
                passed=ok,
                achieved=f"worst {worst:.2f} dB over {lo:.3f}-{hi:.3f} GHz",
                required=f"<= {spec.s11_max_db} dB over the band",
            )
        )
    elif spec.match_mode == "resonance":
        at_target = float(np.interp(spec.freq_ghz, freq_ghz, db))
        checks.append(
            Check(
                name="s11_at_target",
                passed=at_target <= spec.s11_max_db,
                achieved=f"{at_target:.2f} dB at {spec.freq_ghz} GHz",
                required=f"<= {spec.s11_max_db} dB",
            )
        )
    if spec.gain_min_dbi is not None:
        if metrics.gain_dbi is None:
            checks.append(
                Check(
                    name="gain",
                    passed=False,
                    achieved="no far-field data",
                    required=f">= {spec.gain_min_dbi} dBi",
                )
            )
        else:
            checks.append(
                Check(
                    name="gain",
                    passed=metrics.gain_dbi >= spec.gain_min_dbi,
                    achieved=f"{metrics.gain_dbi:.2f} dBi",
                    required=f">= {spec.gain_min_dbi} dBi",
                )
            )
    suggestions: list[str] = []
    if convergence_note:
        suggestions.append(convergence_note)
    if any(c.name == "converged" and not c.passed for c in checks):
        suggestions.append(
            "the adaptive mesh did not converge: re-run with a fine solve or add adaptive passes "
            "before trusting this S11 curve"
        )
    if metrics.spurious_resonances:
        suggestions.append(
            "secondary resonances below the S11 threshold at "
            + ", ".join(f"{f:.3f} GHz" for f in metrics.spurious_resonances)
            + " (check they are acceptable for your application)"
        )
    passed = all(c.passed for c in checks)
    if not passed:
        suggestions.extend(_suggest(spec, metrics, checks))
    if not simulated:
        suggestions.insert(0, "not solved by HFSS: this is NOT a simulation result")
    return Verdict(
        passed=passed,
        engine=metrics.engine,
        checks=checks,
        simulated=simulated,
        suggestions=suggestions,
    )


def _suggest(spec: Spec, metrics: Metrics, checks: list[Check]) -> list[str]:
    out: list[str] = []
    failed = {c.name for c in checks if not c.passed}
    if "f0_within_tolerance" in failed:
        direction = "shorten" if metrics.f0_ghz < spec.freq_ghz else "lengthen"
        out.append(f"resonance is off target: {direction} the resonant dimension")
    if failed & {"s11_over_band", "s11_at_target"}:
        out.append(
            "matching is poor: adjust the feed (inset depth or ground length) or try a thinner substrate"
        )
        if spec.bandwidth_mhz > 0:
            out.append(
                "if the band is wide, try a wideband type (printed monopole) or a thicker low-loss substrate"
            )
    if "gain" in failed:
        out.append("gain is below the target: use a patch (higher gain class) or an array")
    if "lower_edge" in failed:
        edge = metrics.lower_edge_ghz
        if edge is None:
            out.append(
                "no matched band: enlarge the radiator or adjust the feed gap / ground length"
            )
        else:
            direction = "enlarge" if edge > spec.freq_ghz else "shrink"
            out.append(f"lower band edge is off: {direction} the radiator (aperture / disc size)")
    if "axial_ratio" in failed:
        out.append(
            "circular polarization not confirmed: run with --farfield, then tune the corner truncation"
        )
    return out


def write_touchstone(path: Path, freq_ghz: FloatArr, s11: ComplexArr, z0: float = 50.0) -> None:
    """Write a 1-port Touchstone file in RI format."""
    lines = ["! antenna-cli 1-port S-parameters", f"# GHZ S RI R {z0:g}"]
    lines += [f"{f:.9g} {z.real:.9g} {z.imag:.9g}" for f, z in zip(freq_ghz, s11, strict=True)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def read_touchstone(path: Path) -> tuple[FloatArr, ComplexArr]:
    """Read a 1-port Touchstone file (RI, MA or DB formats, GHz/MHz/Hz units)."""
    unit = 1e9
    fmt = "RI"
    f: list[float] = []
    z: list[complex] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.split("!")[0].strip()
        if not line:
            continue
        if line.startswith("#"):
            parts = line[1:].upper().split()
            for p in parts:
                if p in {"HZ", "KHZ", "MHZ", "GHZ"}:
                    unit = {"HZ": 1.0, "KHZ": 1e3, "MHZ": 1e6, "GHZ": 1e9}[p]
                if p in {"RI", "MA", "DB"}:
                    fmt = p
            continue
        a = line.split()
        if len(a) < 3:
            continue
        x, y = float(a[1]), float(a[2])
        if fmt == "RI":
            val = complex(x, y)
        elif fmt == "MA":
            val = x * np.exp(1j * np.deg2rad(y))
        else:
            val = 10 ** (x / 20) * np.exp(1j * np.deg2rad(y))
        f.append(float(a[0]) * unit / 1e9)
        z.append(complex(val))
    if not f:
        raise invalid(f"no S-parameter data in {path.name}", "BAD_SPARAMS")
    return np.array(f, dtype=np.float64), np.array(z, dtype=np.complex128)
