from pathlib import Path

import pytest

TESTDATA = Path(__file__).resolve().parents[2] / "testdata"


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("LOCALLINGUA_HOME", str(home))
    return home


@pytest.fixture
def testdata():
    return TESTDATA
