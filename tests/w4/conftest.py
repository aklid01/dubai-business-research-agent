import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("FAKE_MODE", "1")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "w4_test.db"))
sys.path.insert(0, str(Path(__file__).parent / "injection"))

import pytest


@pytest.fixture(scope="session", autouse=True)
def _db():
    from app.db import init_db

    init_db()
