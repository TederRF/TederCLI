"""Headless tests for the GUI form and evidence formatting."""

from antenna_cli.gui.model import FormState, format_validation, supported_family_ids


def test_form_builds_a_valid_spec():
    spec = FormState().to_spec()
    assert spec.freq_ghz == 2.45 and spec.size_mm == (50.0, 50.0)
    assert spec.substrate == "fr4" and spec.type == "auto"


def test_auto_family_and_substrate_are_not_forced():
    spec = FormState(family="auto", substrate="auto").to_spec()
    assert spec.type == "auto" and spec.substrate is None


def test_unsupported_families_are_not_offered():
    ids = supported_family_ids()
    assert "patch-rect" in ids
    assert "patch-triangular" not in ids and "patch-e-shaped" not in ids


def test_validation_formatting_shows_gates_and_evidence():
    text = format_validation(
        {
            "overall": "fail",
            "engine": "hfss",
            "simulated": True,
            "gates": [
                {
                    "id": "solve_quality",
                    "status": "fail",
                    "checks": [
                        {
                            "id": "convergence",
                            "status": "fail",
                            "measured": 0.065,
                            "expected": "<= 0.03",
                        }
                    ],
                }
            ],
        }
    )
    assert "Overall: FAIL" in text and "solve_quality" in text and "convergence" in text
