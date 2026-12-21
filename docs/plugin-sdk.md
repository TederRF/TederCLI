# Family plugin SDK

A family package registers an entry point in its own `pyproject.toml`:

```toml
[project.entry-points."antenna_cli.families"]
square-loop = "antenna_family_square_loop:SquareLoop"
```

Import only the stable API:

```python
from antenna_cli.sdk import API_VERSION, Family, Design, Spec, Substrate, make_design, rect
```

`API_VERSION` is currently 1. The host refuses incompatible major versions.

## Required family parts

1. Knowledge: a cited knowledge-base entry or documented plugin metadata.
2. Synthesis: deterministic `build(spec, substrate, outline=...)`.
3. Geometry: valid polygons, board containment, port contact and one connected top piece.
4. Simulation recipe: planar lumped-port path today; other recipes come with the engine
   recipe API.
5. Validation: `f0_model(design)` for the fake engine and expected ranges.
6. Fabrication: DRC passes for the declared `fab_class`.

Run the self-checks:

```powershell
antenna families test square-loop
```

See `examples/plugin/antenna_family_square_loop` for a complete package.

## Tuning parameters

A family can expose more than `scale` and `match` by overriding `param_bounds(design)` and
`rebuild_params(design, params)`. `antenna optimize` uses those bounds with Nelder-Mead or
Optuna.
