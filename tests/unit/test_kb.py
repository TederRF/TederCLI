import pytest

from antenna_cli import kb
from antenna_cli.errors import AntennaError


def test_every_entry_has_a_source():
    for coll in ("substrates", "feeds", "types"):
        for entry in kb.collection(coll).values():
            assert entry.source.strip(), entry.id  # type: ignore[attr-defined]


def test_substrate_physical_sanity():
    for s in kb.substrates().values():
        assert s.er > 1 and s.tand > 0 and s.default_h_mm > 0


def test_datasheet_entries_have_test_frequency_and_url():
    for s in kb.substrates().values():
        if s.source_kind == "datasheet":
            assert s.test_freq_ghz
            assert s.source.startswith("http")


def test_unverified_entries_are_flagged():
    assert kb.substrates()["pyralux_ap"].verified is False
    assert kb.substrates()["fr4"].verified is True


def test_project_baseline_values_match_agents_md():
    fr4 = kb.get_substrate("fr4")
    assert (fr4.er, fr4.tand, fr4.default_h_mm) == (4.4, 0.02, 1.524)
    ro = kb.get_substrate("ro4350b")
    assert (ro.er, ro.tand) == (3.48, 0.0037)


def test_type_families_are_known_or_null():
    for t in kb.types().values():
        assert t.family is None or isinstance(t.family, str)


def test_unknown_ids_raise_not_found():
    with pytest.raises(AntennaError) as e:
        kb.get_substrate("nope")
    assert e.value.code == 5
    with pytest.raises(AntennaError):
        kb.collection("nope")


def test_to_substrate_overrides_thickness():
    assert kb.get_substrate("fr4").to_substrate(0.8).h_mm == 0.8
