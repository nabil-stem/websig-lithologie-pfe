"""Test env: in-memory eager Celery + temporary data dir. Must run before app imports."""

import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="websig-tests-"))
os.environ.update(
    {
        "WEBSIG_DATA_DIR": str(_TMP),
        "WEBSIG_CELERY_BROKER_URL": "memory://",
        "WEBSIG_CELERY_RESULT_BACKEND": "cache+memory://",
        "WEBSIG_CELERY_ALWAYS_EAGER": "true",
    }
)
(_TMP / "jobs").mkdir()
(_TMP / "interim").mkdir()

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(scope="session")
def data_dir() -> Path:
    return _TMP


@pytest.fixture()
def client() -> TestClient:
    from app.main import app

    return TestClient(app)
