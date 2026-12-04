import sqlite3
from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

DATABASE_URL = "sqlite:///./netpulse.db"


# Register the deterministic netpulse_name_key SQL function on SQLite connections.
# Its strip().casefold() result matches backend comparisons, including Unicode names;
# SQLite's built-in NOCASE does not provide equivalent Unicode case folding.
# The unique-name expression index calls this function for inserts and name updates.
# External SQLite writers must register the same function when that index is installed.
@event.listens_for(Engine, "connect")
def register_sqlite_name_key(connection, connection_record) -> None:
    if isinstance(connection, sqlite3.Connection):
        connection.create_function(
            "netpulse_name_key",
            1,
            lambda name: name.strip().casefold(),
            deterministic=True,
        )


class Base(DeclarativeBase):
    pass


engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


# Provide one session for the request's repository operations and commit after success.
# If validation/business logic or a database constraint raises, roll back pending writes
# and re-raise the error for FastAPI's response handling. A status change and its alert
# therefore cannot be partially committed. Always close the session to release resources.
def get_session() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()
