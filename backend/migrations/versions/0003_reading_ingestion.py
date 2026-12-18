"""Add collector registrations and persisted readings."""

import secrets

from alembic import op
import sqlalchemy as sa

revision = "0003_reading_ingestion"
down_revision = "0002_accounts_households"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "collectors",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("household_id", sa.String(36), sa.ForeignKey("households.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("token_hash", sa.String(64), unique=True),
        sa.Column("last_contact_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_collectors_household_id", "collectors", ["household_id"])
    op.create_table(
        "devices",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("collector_id", sa.String(36), sa.ForeignKey("collectors.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("scope", sa.String(12), nullable=False),
        sa.Column("model", sa.Text()),
        sa.Column("reading_revision", sa.BigInteger(), nullable=False, server_default="0"),
    )
    op.create_index("ix_devices_collector_id", "devices", ["collector_id"])
    op.create_table(
        "ingestion_runs",
        sa.Column("household_id", sa.String(36), sa.ForeignKey("households.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("run_id", sa.String(128), primary_key=True),
        sa.Column("collector_id", sa.String(36), sa.ForeignKey("collectors.id", ondelete="CASCADE"), nullable=False),
        sa.Column("clock_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reset_schedule", sa.JSON(), nullable=False),
    )
    op.create_table(
        "readings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("collector_id", sa.String(36), sa.ForeignKey("collectors.id", ondelete="CASCADE"), nullable=False),
        sa.Column("device_id", sa.String(36), sa.ForeignKey("devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("run_key", sa.String(128), nullable=False),
        sa.Column("event_id", sa.String(36), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("energy_kwh", sa.Text()),
        sa.Column("epoch", sa.Integer(), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.UniqueConstraint("collector_id", "event_id", name="uq_readings_event"),
        sa.UniqueConstraint("device_id", "run_key", "observed_at", name="uq_readings_observation"),
    )
    has_counter = sa.text("energy_kwh IS NOT NULL")
    op.create_index("ix_readings_counter", "readings", ["device_id", "run_key", "observed_at"],
                    sqlite_where=has_counter, postgresql_where=has_counter)
    op.create_table(
        "ingestion_registrations",
        sa.Column("household_id", sa.String(36), sa.ForeignKey("households.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("resource", sa.String(16), primary_key=True),
        sa.Column("key_hash", sa.String(64), primary_key=True),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("response", sa.JSON(), nullable=False),
    )
    state = sa.table("service_state", sa.column("key", sa.String()), sa.column("value", sa.Text()))
    op.bulk_insert(state, [{"key": "reading_cursor_secret", "value": secrets.token_hex(32)}])


def downgrade():
    op.execute("DELETE FROM service_state WHERE key = 'reading_cursor_secret'")
    op.drop_table("ingestion_registrations")
    op.drop_table("readings")
    op.drop_table("ingestion_runs")
    op.drop_table("devices")
    op.drop_table("collectors")
