from __future__ import annotations

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--run-hfss", action="store_true", default=False, help="run tests that need HFSS Student"
    )


@pytest.fixture(autouse=True)
def _no_accidental_real_hfss(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The isolated HFSS runner refuses to launch AEDT unless the test opted in with --run-hfss."""
    if not request.config.getoption("--run-hfss"):
        monkeypatch.setenv("ANTENNA_FORBID_REAL_HFSS", "1")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--run-hfss"):
        return
    skip = pytest.mark.skip(reason="needs HFSS Student; pass --run-hfss")
    for item in items:
        if "hfss" in item.keywords:
            item.add_marker(skip)
