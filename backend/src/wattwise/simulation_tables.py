from sqlalchemy import BigInteger, Boolean, Column, DateTime, ForeignKey, ForeignKeyConstraint, String, Table, Text

from .db import metadata
from .ingestion_tables import collectors, runs

simulations = Table(
    "simulations", metadata,
    Column("household_id", String(36), primary_key=True),
    Column("run_id", String(128), primary_key=True),
    Column("collector_id", ForeignKey(collectors.c.id), nullable=False, unique=True),
    Column("seed", BigInteger, nullable=False),
    Column("version", String(16), nullable=False),
    Column("scenario", String(16), nullable=False),
    Column("timezone", Text, nullable=False),
    Column("history_start", DateTime(timezone=True), nullable=False),
    Column("history_end", DateTime(timezone=True), nullable=False),
    Column("cutoff_at", DateTime(timezone=True), nullable=False),
    Column("state", String(16), nullable=False),
    Column("imported", Boolean, nullable=False),
    Column("progress_at", DateTime(timezone=True)),
    Column("last_contact_at", DateTime(timezone=True)),
    Column("last_heartbeat_at", DateTime(timezone=True)),
    ForeignKeyConstraint(["household_id", "run_id"], [runs.c.household_id, runs.c.run_id], ondelete="CASCADE"),
)
