"""Export golden fixtures from the private legacy `hfss/` tree (maintainers only).

Run from the workspace root, with the legacy code importable:
    powershell -File antenna-cli\\scripts\\run.ps1 antenna-cli\\scripts\\export_golden.py

It writes small JSON files to antenna-cli/tests/golden/ containing the validated octopus
copper polygons and the metrics the legacy `geometry_metrics` reports. No legacy code,
AEDT projects or documents are copied.
"""

from __future__ import annotations

import json
import sys
from dataclasses import fields
from pathlib import Path

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))

from hfss.build_curled_octopus_monopole import CurledOctopusConfig, buffered_arm_polygon  # noqa: E402
from hfss.inverse_design import geometry_metrics  # noqa: E402
from shapely.geometry import Point, Polygon, box, mapping  # noqa: E402
from shapely.ops import unary_union  # noqa: E402

CASES = ["compact40_edgeport_final", "candidate_opt_2p45"]
OUT = ROOT / "antenna-cli" / "tests" / "golden"


def load_config(case: str) -> CurledOctopusConfig:
    data = json.loads((ROOT / "hfss" / "gui_generated" / case / "config.json").read_text())
    names = {f.name for f in fields(CurledOctopusConfig)}
    return CurledOctopusConfig(**{k: v for k, v in data.items() if k in names})


def export(case: str) -> dict:
    cfg = load_config(case)
    metrics = geometry_metrics(cfg)
    half = cfg.board_size_mm / 2
    hub = Point(0, cfg.body_center_y_mm).buffer(cfg.body_radius_mm, quad_segs=32)
    arms = [Polygon(buffered_arm_polygon(cfg, i)) for i in range(8)]
    feed = box(
        -cfg.feed_width_mm / 2, cfg.feed_bottom_y_mm, cfg.feed_width_mm / 2, cfg.body_center_y_mm
    )
    top = unary_union([hub, feed, *arms])
    ground = box(-half, cfg.feed_bottom_y_mm, half, cfg.feed_bottom_y_mm + cfg.ground_length_mm)

    def shift(g):  # legacy origin is the board centre; new origin is the lower-left corner
        from shapely.affinity import translate

        return translate(g, half, -cfg.feed_bottom_y_mm)

    return {
        "case": case,
        "source": "legacy hfss.build_curled_octopus_monopole + hfss.inverse_design.geometry_metrics",
        "board_mm": [cfg.board_size_mm, cfg.board_size_mm - (cfg.feed_bottom_y_mm + half)],
        "board_offset_y_mm": cfg.feed_bottom_y_mm + half,
        "substrate": {
            "er": cfg.substrate_permittivity,
            "tand": cfg.substrate_loss_tangent,
            "h_mm": cfg.substrate_height_mm,
        },
        "feed_width_mm": cfg.feed_width_mm,
        "top": mapping(shift(top)),
        "bottom": mapping(shift(ground)),
        "arms": [mapping(shift(a.difference(hub.buffer(0.1)))) for a in arms],
        "legacy_metrics": metrics,
        "legacy_rules": {"min_exposed_arm_gap_mm": 0.2, "feed_clearance_mm": cfg.feed_clearance_mm},
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for case in CASES:
        data = export(case)
        (OUT / f"{case}.json").write_text(json.dumps(data, indent=1))
        print(case, data["legacy_metrics"]["minimum_exposed_arm_gap_mm"], data["board_mm"])


if __name__ == "__main__":
    main()
