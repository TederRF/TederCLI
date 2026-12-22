"""Service contracts that need no solve. Solve workflows are in tests/integration."""

from pathlib import Path

from antenna_cli import service
from antenna_cli.schemas import Spec
from antenna_cli.store import Store


def test_project_init_and_dry_run(tmp_path):
    path = tmp_path / "antenna.yaml"
    spec = Spec(freq_ghz=2.45, size_mm=(50, 50), substrate="fr4")
    created = service.project_init(path, spec, name="demo", family="patch-rect")
    assert Path(created["path"]).is_file()
    dry = service.project_run(Store(tmp_path / "home"), path, dry_run=True)
    assert dry["dry_run"] is True and dry["design"]["family"] == "patch-rect"


def test_family_test_and_schema_contract():
    assert service.family_test("patch-rect")["ok"] is True
    schema = service.schema_dump()
    assert {"ValidationReport", "RunManifest", "Spec", "Design"} <= set(schema)
