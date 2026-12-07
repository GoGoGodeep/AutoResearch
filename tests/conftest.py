import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEST_DATA = Path(tempfile.mkdtemp(prefix="arl-test-"))
os.environ["AR_DATA_DIR"] = str(TEST_DATA)
os.environ.setdefault("AR_LOGIN_RATE_LIMIT", "1000")
os.environ.setdefault("PYTHONUTF8", "1")
os.environ.pop("AR_ALLOW_HOLDOUT", None)

import pytest  # noqa: E402

from auto_research.db import init_db  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def initialized():
    init_db(seed_demo=True)
    yield


@pytest.fixture(scope="session")
def data_dir():
    return TEST_DATA