"""测试夹具：默认用 SQLite 内存库离线跑，不依赖任何外部服务。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from cal.data import seed_database  # noqa: E402
from cal.db import create_db_engine, create_schema  # noqa: E402


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture()
def session(tmp_path: Path):
    db_url = os.environ.get("CAL_TEST_DB_URL", "sqlite+pysqlite:///:memory:")
    engine = create_db_engine(db_url)
    create_schema(engine)
    with Session(engine) as sess:
        seed_database(sess, seed=20260301)
        sess.commit()
        yield sess
    engine.dispose()


@pytest.fixture()
def env_vars(tmp_path: Path) -> dict[str, str]:
    """CLI 子进程用的一组最小环境变量（不含任何口令）。"""
    return {
        "CAL_DB_URL": "sqlite+pysqlite:///:memory:",
        "CAL_OUTPUT_DIR": str(tmp_path / "out"),
        "CAL_SEED": "20260301",
        "PYTHONPATH": str(REPO_ROOT),
        "PYTHONIOENCODING": "utf-8",
    }
