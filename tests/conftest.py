import pytest


@pytest.fixture(autouse=True)
def keep_diagnostics_out_of_the_repository(tmp_path, monkeypatch):
    """Code under test records what it did into data/diagnostics.json; a test run must never touch the real file."""
    monkeypatch.setenv("RADAR_DIAG", str(tmp_path / "diagnostics.json"))
