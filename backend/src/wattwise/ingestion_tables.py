from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Index, Integer, JSON, String, Table, Text, UniqueConstraint

from .db import households, metadata

CURSOR_KEY = "reading_cursor_secret"

collectors = Table(
    "collectors", metadata,
    Column("id", String(36), primary_key=True),
    Column("household_id", ForeignKey(households.c.id, ondelete="CASCADE"), nullable=False, index=True),
    Column("name", Text, nullable=False),
    Column("source", String(16), nullable=False),
    Column("token_hash", String(64), unique=True),
    Column("last_contact_at", DateTime(timezone=True)),
)
devices = Table(
    "devices", metadata,
    Column("id", String(36), primary_key=True),
    Column("collector_id", ForeignKey(collectors.c.id, ondelete="CASCADE"), nullable=False, index=True),
    Column("name", Text, nullable=False),
    Column("scope", String(12), nullable=False),
    Column("model", Text),
    Column("reading_revision", BigInteger, nullable=False, server_default="0"),
)
runs = Table(
    "ingestion_runs", metadata,
    Column("household_id", ForeignKey(households.c.id, ondelete="CASCADE"), primary_key=True),
    Column("run_id", String(128), primary_key=True),
    Column("collector_id", ForeignKey(collectors.c.id, ondelete="CASCADE"), nullable=False),
    Column("clock_at", DateTime(timezone=True), nullable=False),
    Column("reset_schedule", JSON, nullable=False),
)
readings = Table(
    "readings", metadata,
    Column("id", String(36), primary_key=True),
    Column("collector_id", ForeignKey(collectors.c.id, ondelete="CASCADE"), nullable=False),
    Column("device_id", ForeignKey(devices.c.id, ondelete="CASCADE"), nullable=False),
    Column("run_key", String(128), nullable=False),
    Column("event_id", String(36), nullable=False),
    Column("observed_at", DateTime(timezone=True), nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=False),
    Column("energy_kwh", Text),
    Column("epoch", Integer, nullable=False),
    Column("payload", Text, nullable=False),
    UniqueConstraint("collector_id", "event_id", name="uq_readings_event"),
    UniqueConstraint("device_id", "run_key", "observed_at", name="uq_readings_observation"),
)
Index("ix_readings_counter", readings.c.device_id, readings.c.run_key, readings.c.observed_at,
      sqlite_where=readings.c.energy_kwh.is_not(None), postgresql_where=readings.c.energy_kwh.is_not(None))

registrations = Table(
    "ingestion_registrations", metadata,
    Column("household_id", ForeignKey(households.c.id, ondelete="CASCADE"), primary_key=True),
    Column("resource", String(16), primary_key=True),
    Column("key_hash", String(64), primary_key=True),
    Column("request_hash", String(64), nullable=False),
    Column("response", JSON, nullable=False),
)
