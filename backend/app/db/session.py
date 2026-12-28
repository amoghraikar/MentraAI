import logging
import os
from pathlib import Path
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool
from app.core.config import settings

logger = logging.getLogger("mentra.db")


def _resolve_database_url() -> str:
    """Resolve DB URL from env vars (supports Vercel Prisma Postgres/Neon/Supabase).

    Skips ``prisma+postgres://`` Accelerate URLs because SQLAlchemy + psycopg2
    require a direct ``postgresql://`` or ``postgres://`` connection string.
    """
    candidates = [
        os.getenv("POSTGRES_URL"),
        os.getenv("DATABASE_URL"),
        os.getenv("DATABASE_URL_POOLED"),
        os.getenv("POSTGRES_URL_NON_POOLING"),
        settings.DATABASE_URL,
    ]
    for raw in candidates:
        if not raw:
            continue
        url = raw.strip()
        if url.startswith("prisma+postgres://") or url.startswith("prisma://"):
            continue
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://"):]
        return url
    return settings.DATABASE_URL


DATABASE_URL = _resolve_database_url()

if DATABASE_URL.startswith("sqlite"):
    engine = create_engine(
        DATABASE_URL,
        connect_args={"check_same_thread": False},
    )
else:
    try:
        is_vercel = bool(os.getenv("VERCEL"))
        engine_kwargs = {
            "pool_pre_ping": True,
            "connect_args": {"connect_timeout": 10 if is_vercel else 2},
        }
        if is_vercel:
            engine_kwargs["poolclass"] = NullPool
        else:
            engine_kwargs["pool_size"] = 10
            engine_kwargs["max_overflow"] = 20
            engine_kwargs["pool_recycle"] = 1800

        test_engine = create_engine(DATABASE_URL, **engine_kwargs)
        with test_engine.connect() as conn:
            pass
        engine = test_engine
        logger.info("Connected to PostgreSQL database successfully.")
    except Exception as e:
        if os.getenv("VERCEL"):
            db_path = Path("/tmp/mentra.db")
            logger.warning(
                "PostgreSQL unavailable on Vercel (%s). Using ephemeral SQLite at %s. "
                "Add Neon/Supabase/Postgres in Vercel Storage for persistence.",
                e,
                db_path,
            )
        else:
            logger.warning(
                "PostgreSQL database not available on %s (%s). Falling back to local SQLite database (mentra.db).",
                DATABASE_URL,
                e,
            )
            db_path = Path(__file__).resolve().parent.parent.parent / "mentra.db"
        engine = create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False},
        )


@event.listens_for(engine, "connect")
def _configure_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    if engine.dialect.name == "sqlite":
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA cache_size=-16000;")
        cursor.execute("PRAGMA temp_store=MEMORY;")
        cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
