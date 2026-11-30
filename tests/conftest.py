"""
conftest.py — Setup comun pentru teste: proiectul pe sys.path și izolare totală
de datele reale (settings.json și history.db sunt mutate în tmp_path).
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import history  # noqa: E402
import settings  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr(history, "DB_FILE", str(tmp_path / "history.db"))
