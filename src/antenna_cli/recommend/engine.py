"""Deterministic, rule-based recommender for antenna type, feed and substrate.

Every rule appends a human-readable reason with its score contribution, and cites the
knowledge-base entry it used. There is no randomness and no learned model.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry

from .. import kb
from ..errors import AntennaError, invalid
from ..families import get_family
from ..schemas import Spec
from ..synth import equations as eq

# Qualitative capability ceilings, derived from the textbook classes in kb/types.yaml.
BANDWIDTH_CEILING_PCT = {
    "narrow": 5.0,
    "narrow_to_medium": 10.0,
    "medium": 20.0,
    "wide": 50.0,
    "very_wide": 200.0,
}
GAIN_CEILING_DBI = {"low": 3.5, "medium": 8.0}
LOSS_WEIGHT = 20.0  # penalty = LOSS_WEIGHT * f_GHz * tan(delta)
COST_WEIGHT = 1.2
COST_RANK = {"low": 0, "medium": 1, "high": 2}
BANDWIDTH_FIT_BONUS = 1.5
COMPACT_BONUS = 1.0


@dataclass
class Candidate:
    type_id: str
    family: str
    feed_id: str
    substrate_id: str
    score: float = 10.0
    accepted: bool = True
    reasons: list[str] = field(default_factory=list)
    rejections: list[str] = field(default_factory=list)
    board_mm: tuple[float, float] | None = None
    h_mm: float | None = None

    def add(self, delta: float, reason: str) -> None:
        self.score += delta
        self.reasons.append(f"{delta:+.2f}: {reason}")

    def reject(self, reason: str) -> None:
        self.accepted = False
        self.rejections.append(reason)

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type_id,
            "family": self.family,
            "feed": self.feed_id,
            "substrate": self.substrate_id,
            "h_mm": self.h_mm,
            "score": round(self.score, 3),
            "accepted": self.accepted,
            "board_mm": list(self.board_mm) if self.board_mm else None,
            "reasons": self.reasons,
            "rejections": self.rejections,
        }


def _eligible_types(spec: Spec, has_image: bool) -> list[kb.TypeEntry]:
    out = []
    for t in kb.types().values():
        if t.family is None or not t.supported:
            continue
        if not get_family(t.family).supported:
            continue
        uses_image = bool(t.image_roles)
        if has_image != uses_image:
            continue
        if has_image and spec.role not in t.image_roles:
            continue
        if spec.type != "auto" and spec.type != t.id:
            continue
        out.append(t)
    return out


def recommend(
    spec: Spec, *, outline: BaseGeometry | None = None, limit: int = 5
) -> list[Candidate]:
    """Rank (type, substrate) pairs for `spec`. Raises if the spec cannot be served at all."""
    has_image = outline is not None
    types = [t for t in _eligible_types(spec, has_image) if t.polarization == spec.polarization]
    if spec.polarization == "circular" and has_image:
        raise AntennaError(
            "circular polarization is not available for image-shaped antennas; "
            "use the truncated-corner patch (type patch-cp-truncated)",
            subcode="UNSUPPORTED_SPEC",
        )
    if not types:
        raise invalid(
            f"no generator available for type={spec.type!r}, role={spec.role!r}, "
            f"image={'yes' if has_image else 'no'}",
            "NO_CANDIDATE",
            available=sorted(t.id for t in kb.types().values() if t.family),
        )
    if spec.substrate:
        entry = kb.get_substrate(spec.substrate)
        subs = [entry]
    else:
        subs = [s for s in kb.substrates().values() if s.verified]
    if spec.flexible:
        subs = [s for s in subs if s.flexible]
        if not subs:
            raise invalid(
                "no verified flexible substrate in the knowledge base; "
                "pick one explicitly with --substrate once its datasheet values are confirmed",
                "NO_CANDIDATE",
            )

    lam0 = eq.wavelength_mm(spec.freq_ghz)
    placeholder = outline if outline is not None else Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])
    cands: list[Candidate] = []
    for t in types:
        assert t.family is not None
        fam = get_family(t.family)
        for s in subs:
            c = Candidate(t.id, t.family, fam.feed_id, s.id)
            if not s.verified:
                c.add(-3.0, f"substrate {s.id} is unverified (see kb)")
            # Bandwidth. Very-wideband types read freq as the lower band edge, so their
            # fractional bandwidth is measured about the band centre f + bw/2.
            if t.bandwidth_class == "very_wide":
                bw_pct = spec.bandwidth_mhz / (spec.freq_ghz * 1000 + spec.bandwidth_mhz / 2) * 100
                if spec.bandwidth_mhz == 0:
                    c.add(-0.5, "very-wideband type for a single frequency: larger than needed")
            else:
                bw_pct = spec.bandwidth_mhz / (spec.freq_ghz * 1000) * 100
            if bw_pct > 0:
                ceiling = BANDWIDTH_CEILING_PCT.get(t.bandwidth_class, 5.0)
                if bw_pct > ceiling:
                    c.reject(
                        f"needs {bw_pct:.1f} % bandwidth; {t.id} is a {t.bandwidth_class} "
                        f"antenna (about {ceiling:g} % max) [{t.source}]"
                    )
                else:
                    c.add(
                        BANDWIDTH_FIT_BONUS,
                        f"{t.bandwidth_class} bandwidth class covers {bw_pct:.1f} %",
                    )
            # Gain
            if spec.gain_min_dbi is not None:
                ceiling_g = GAIN_CEILING_DBI.get(t.gain_class, 3.5)
                if spec.gain_min_dbi > ceiling_g:
                    c.reject(
                        f"needs {spec.gain_min_dbi:g} dBi; {t.id} is a {t.gain_class}-gain "
                        f"antenna (about {ceiling_g:g} dBi max)"
                    )
            # Substrate thickness vs wavelength in the dielectric
            lam_d = lam0 / (s.er**0.5)
            lo_r, hi_r = t.min_substrate_h_over_lambda, t.max_substrate_h_over_lambda
            valid = [h for h in s.stock_h_mm if lo_r <= h / lam_d <= hi_r]
            if not valid:
                c.reject(
                    f"no stock thickness of {s.id} ({', '.join(f'{h:g}' for h in s.stock_h_mm)} mm) "
                    f"gives h/lambda_d in [{lo_r}, {hi_r}] for {t.id} at {spec.freq_ghz:g} GHz"
                )
            elif s.default_h_mm in valid:
                c.h_mm = s.default_h_mm
            else:
                mid = (lo_r + hi_r) / 2 * lam_d
                c.h_mm = min(valid, key=lambda h: abs(h - mid))
                c.add(
                    -0.2,
                    f"uses {c.h_mm:g} mm {s.id} instead of the {s.default_h_mm:g} mm default (confirm stock)",
                )
            # Loss and cost
            c.add(
                -LOSS_WEIGHT * spec.freq_ghz * s.tand,
                f"dielectric loss of {s.id} at {spec.freq_ghz:g} GHz (tan d={s.tand})",
            )
            c.add(-COST_WEIGHT * COST_RANK[s.cost], f"{s.cost} cost of {s.id}")
            # Size, using the real geometry builder
            if c.accepted:
                try:
                    d = fam.build(
                        spec,
                        s.to_substrate(c.h_mm),
                        outline=placeholder if fam.needs_outline else None,
                    )
                    c.board_mm = d.board_mm
                    if spec.size_mm:
                        area_frac = (d.board_mm[0] * d.board_mm[1]) / (
                            spec.size_mm[0] * spec.size_mm[1]
                        )
                        c.add(
                            COMPACT_BONUS * (1 - area_frac),
                            f"uses {area_frac * 100:.0f} % of the size limit",
                        )
                except AntennaError as exc:
                    c.reject(f"{exc.message}")
            cands.append(c)
    cands.sort(key=lambda c: (not c.accepted, -c.score, c.type_id, c.substrate_id))
    if not any(c.accepted for c in cands):
        raise AntennaError(
            "no antenna type and substrate meet the specification",
            subcode="SPEC_INFEASIBLE",
            details={"rejections": [c.to_dict() for c in cands[: limit or 10]]},
        )
    return cands[:limit] if limit else cands
