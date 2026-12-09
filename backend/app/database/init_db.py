"""Create extensions and tables. Idempotent.

Schema migrations: v0.1 uses `create_all`; introduce Alembic before the first production deploy that
must preserve data across schema changes.
"""
from __future__ import annotations

from sqlalchemy import text

from app.core.logging import get_logger
from app.database.models import Base
from app.database.session import get_engine

log = get_logger(__name__)


def init_db(drop: bool = False) -> None:
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
    if drop:
        Base.metadata.drop_all(engine)
        with engine.begin() as conn:  # LangGraph checkpoints reference investigations that no longer exist
            conn.execute(text("DROP TABLE IF EXISTS checkpoint_writes, checkpoint_blobs, checkpoints, "
                              "checkpoint_migrations"))
    Base.metadata.create_all(engine)
    log.info("Database schema ready (%d tables)", len(Base.metadata.tables))


if __name__ == "__main__":
    import sys

    from app.core.logging import configure_logging

    configure_logging()
    init_db(drop="--drop" in sys.argv)
