"""Content-hash solve cache: identical designs never solve twice unless --no-cache."""

import numpy as np

from antenna_cli import kb
from antenna_cli.engine import hfss
from antenna_cli.engine.base import SolveResult
from antenna_cli.families import get_family
from antenna_cli.profile import ANS_YS, STUDENT
from antenna_cli.schemas import Spec


def _res(notes=()):
    f = np.linspace(2.0, 3.0, 11)
    return SolveResult(
        freq_ghz=f,
        s11=np.full(f.shape, 0.1 + 0j),
        mesh_elements=1234,
        delta_s=0.02,
        notes=list(notes),
    )


def _design():
    sub = kb.get_substrate("fr4").to_substrate()
    return get_family("patch-rect").build(Spec(freq_ghz=2.45), sub)


def test_key_is_stable_and_sensitive():
    d = _design()
    k = hfss.cache_key(d, STUDENT, fine=False, farfield=False)
    assert k == hfss.cache_key(d, STUDENT, fine=False, farfield=False)
    assert k != hfss.cache_key(d, STUDENT, fine=True, farfield=False)
    assert k != hfss.cache_key(d, ANS_YS, fine=False, farfield=False)
    assert k != hfss.cache_key(
        d.model_copy(update={"name": "other"}), STUDENT, fine=False, farfield=False
    )


def test_round_trip_and_notes(tmp_path):
    run = tmp_path / "runs" / "job1"
    run.mkdir(parents=True)
    hfss.write_cached(run, "abc123", _res())
    hit = hfss.read_cached(run, "abc123", lambda m: None)
    assert hit is not None and hit.mesh_elements == 1234
    assert any("cached solve abc123" in n for n in hit.notes)
    assert hfss.read_cached(run, "missing", lambda m: None) is None
