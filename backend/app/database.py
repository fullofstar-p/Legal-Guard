from pathlib import Path
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings


def _build_engine():
    db_url = settings.database_url
    connect_args = {}
    if db_url.startswith("sqlite"):
        # Ensure parent directory exists for SQLite file
        if ":///" in db_url:
            raw_path = db_url.split(":///", 1)[1]
            if raw_path != ":memory:":
                Path(raw_path).parent.mkdir(parents=True, exist_ok=True)
        connect_args = {"check_same_thread": False}
    engine = create_engine(db_url, connect_args=connect_args, future=True)

    if db_url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return engine


engine = _build_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_schema_migrations(target_engine=None):
    """Idempotently adds new columns to existing local SQLite/PostgreSQL databases without data loss."""
    eng = target_engine or engine
    insp = inspect(eng)
    existing_tables = set(insp.get_table_names())

    migrations = [
        ("users", "department_id", "VARCHAR(36)"),
        ("users", "password_hash", "VARCHAR(255) DEFAULT ''"),
        ("users", "is_active", "BOOLEAN DEFAULT 1"),
        ("users", "must_change_password", "BOOLEAN DEFAULT 0"),
        ("users", "token_version", "INTEGER DEFAULT 1"),
        ("users", "failed_login_attempts", "INTEGER DEFAULT 0"),
        ("users", "locked_until", "DATETIME"),
        ("users", "last_login_at", "DATETIME"),
        ("compliance_rules", "legal_source", "TEXT DEFAULT ''"),
        ("compliance_rules", "source_type", "VARCHAR(80) DEFAULT ''"),
        ("compliance_rules", "owner_department", "VARCHAR(100) DEFAULT ''"),
        ("compliance_rules", "embedding_json", "TEXT DEFAULT '[]'"),
        ("audit_tasks", "rule_set_ids_json", "TEXT DEFAULT '[]'"),
        ("audit_findings", "owner_department", "VARCHAR(100) DEFAULT ''"),
    ]
    with eng.begin() as conn:
        for table_name, col_name, col_def in migrations:
            if table_name not in existing_tables:
                continue
            cols = {c["name"] for c in insp.get_columns(table_name)}
            if col_name not in cols:
                conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}"))
