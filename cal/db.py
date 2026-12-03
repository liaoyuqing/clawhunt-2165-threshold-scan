"""引擎与会话构造（SQLite 内存库为默认离线路径，可选 PostgreSQL 16 加验）。"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from cal.models import Base


def create_db_engine(db_url: str) -> Engine:
    """按环境变量里的地址建引擎。

    SQLite 内存库使用 StaticPool + check_same_thread=False，保证同一进程内
    多次取连接仍指向同一个内存库；SQLite 文件与 PostgreSQL 走默认连接池。
    """
    url = make_url(db_url)
    kwargs: dict[str, object] = {"future": True, "pool_pre_ping": True}
    if url.get_backend_name() == "sqlite":
        if not url.database or url.database == ":memory:":
            kwargs["poolclass"] = StaticPool
            kwargs["connect_args"] = {"check_same_thread": False}
        engine = create_engine(db_url, **kwargs)

        @event.listens_for(engine, "connect")
        def _sqlite_pragma(dbapi_conn, _record):  # pragma: no cover - 驱动回调
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        return engine
    return create_engine(db_url, **kwargs)


def create_schema(engine: Engine) -> None:
    Base.metadata.create_all(engine)


def drop_schema(engine: Engine) -> None:
    Base.metadata.drop_all(engine)


@contextmanager
def session_scope(db_url: str) -> Iterator[Session]:
    engine = create_db_engine(db_url)
    create_schema(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
        engine.dispose()
