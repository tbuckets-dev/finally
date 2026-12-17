"""Fixtures for app.db tests: a fresh, seeded database per test."""

import pytest

from app import db


@pytest.fixture
def fresh_db(tmp_path):
    path = tmp_path / "test.db"
    db.init_db(path)
    return path
