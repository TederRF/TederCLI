"""Flat tissue phantoms for SAR studies (C8).

Dielectric properties are approximate 2.45 GHz values from the IT'IS Foundation tissue
properties database (Gabriel dispersion model). They are design-study inputs, not a
compliance measurement.
"""

from __future__ import annotations

TISSUES: dict[str, dict[str, float]] = {
    "muscle": {"er": 52.7, "conductivity_s_m": 1.74, "density_kg_m3": 1050.0},
    "skin": {"er": 38.0, "conductivity_s_m": 1.46, "density_kg_m3": 1100.0},
    "fat": {"er": 5.28, "conductivity_s_m": 0.10, "density_kg_m3": 920.0},
}
SOURCE = "IT'IS Foundation tissue properties database (itis.swiss/virtual-population), 2.45 GHz"
