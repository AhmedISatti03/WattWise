from pathlib import Path

from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, MetaData, String, Table, Text, BigInteger
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine, make_url

from .config import BACKEND_ROOT

SCHEMA_REVISION = "0002_accounts_households"
metadata = MetaData()

accounts = Table(
    "accounts", metadata,
    Column("id", String(36), primary_key=True),
    Column("email", String(254), nullable=False),
    Column("password_hash", Text, nullable=False),
)
account_sessions = Table(
    "account_sessions", metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("account_id", ForeignKey(accounts.c.id), nullable=False),
    Column("csrf_token", String(64), nullable=False),
    Column("expires_at", BigInteger, nullable=False),
)
households = Table(
    "households", metadata,
    Column("id", String(36), primary_key=True),
    Column("account_id", ForeignKey(accounts.c.id), nullable=False),
    Column("name", Text, nullable=False),
    Column("timezone", Text, nullable=False),
    Column("billing_cycle", JSON(none_as_null=True)),
    Column("budget", JSON(none_as_null=True)),
    Column("tariff", JSON(none_as_null=True)),
    Column("revision", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)


def build_engine(database_url: str) -> Engine:
    url = make_url(database_url)
    kwargs = {"pool_pre_ping": True, "hide_parameters": True}
    if url.get_backend_name() == "sqlite":
        if url.database and url.database != ":memory:":
            path = Path(url.database)
            if not path.is_absolute():
                path = BACKEND_ROOT / path
            path.parent.mkdir(parents=True, exist_ok=True)
            url = url.set(database=str(path))
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 5}
    elif url.get_backend_name() == "postgresql":
        kwargs["connect_args"] = {"connect_timeout": 3}
    engine = create_engine(url, **kwargs)
    if url.get_backend_name() == "sqlite":
        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys = ON")

    return engine


def database_ready(engine: Engine) -> bool:
    # Migrations run explicitly; a responding database alone is not readiness.
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            revisions = set(conn.execute(text("SELECT version_num FROM alembic_version")).scalars())
            conn.execute(text("SELECT key, value FROM service_state LIMIT 1"))
            for table in (accounts, account_sessions, households):
                conn.execute(table.select().limit(0))
            return revisions == {SCHEMA_REVISION}
    except Exception:
        # Do not expose credentials, driver details or connection strings via HTTP.
        return False
