from collections.abc import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from src.config import settings

# Owner engine — ingesta, migraciones
engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
)

SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)

# Read-only engine — agente IA
engine_ro = create_engine(
    settings.database_url_ro,
    pool_pre_ping=True,
    pool_size=3,
    max_overflow=5,
)


@event.listens_for(engine_ro, "connect")
def _set_readonly(dbapi_conn, _record) -> None:
    """Garantiza que la conexión read-only nunca pueda mutar datos."""
    with dbapi_conn.cursor() as cur:
        cur.execute("SET default_transaction_read_only = on;")
        cur.execute("SET statement_timeout = '5s';")
        cur.execute("SET idle_in_transaction_session_timeout = '5s';")


SessionRO = sessionmaker(bind=engine_ro, autocommit=False, autoflush=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_db_ro() -> Generator[Session, None, None]:
    db = SessionRO()
    try:
        yield db
    finally:
        db.close()
