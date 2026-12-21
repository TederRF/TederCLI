"""Tune sessions reuse one AEDT desktop, then stop it. No real AEDT is started."""

import os
from pathlib import Path

from antenna_cli.tune import loop


def test_reuse_keeps_then_stops_desktop(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(loop, "stop_owned_session", lambda rd: seen.append(Path(rd)))
    monkeypatch.setattr(
        loop,
        "read_owned_session",
        lambda rd: {"owner": "antenna-cli", "aedt_pid": 4242, "port": 50051},
    )
    monkeypatch.delenv("ANTENNA_AEDT_PID", raising=False)
    monkeypatch.delenv("ANTENNA_KEEP_DESKTOP", raising=False)
    r = loop._DesktopReuse("hfss", lambda m: None)
    r.start()
    assert os.environ["ANTENNA_KEEP_DESKTOP"] == "1"
    r.after_job(tmp_path)
    assert r.pid == 4242 and os.environ["ANTENNA_AEDT_PID"] == "4242"
    r.close()
    assert seen == [tmp_path]
    assert "ANTENNA_KEEP_DESKTOP" not in os.environ and "ANTENNA_AEDT_PID" not in os.environ


def test_reuse_leaves_a_user_session_alone(monkeypatch):
    monkeypatch.setenv("ANTENNA_AEDT_PID", "40412")
    called = []
    monkeypatch.setattr(loop, "stop_owned_session", lambda rd: called.append(rd))
    r = loop._DesktopReuse("hfss", lambda m: None)
    r.start()
    r.close()
    assert called == []
    assert os.environ["ANTENNA_AEDT_PID"] == "40412"
    assert "ANTENNA_KEEP_DESKTOP" not in os.environ


def test_fake_engine_never_touches_aedt(monkeypatch):
    monkeypatch.delenv("ANTENNA_AEDT_PID", raising=False)
    called = []
    monkeypatch.setattr(loop, "stop_owned_session", lambda rd: called.append(rd))
    r = loop._DesktopReuse("fake", lambda m: None)
    r.start()
    r.after_job(Path("."))
    r.close()
    assert called == [] and "ANTENNA_KEEP_DESKTOP" not in os.environ
