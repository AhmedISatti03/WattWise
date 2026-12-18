"""Persist synthetic replay recipes, writer state and scenario-time contact."""

from alembic import op
import sqlalchemy as sa

revision = "0004_synthetic_replay"
down_revision = "0003_reading_ingestion"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "simulations",
        sa.Column("household_id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(128), primary_key=True),
        sa.Column("collector_id", sa.String(36), sa.ForeignKey("collectors.id"), nullable=False, unique=True),
        sa.Column("seed", sa.BigInteger(), nullable=False),
        sa.Column("version", sa.String(16), nullable=False),
        sa.Column("scenario", sa.String(16), nullable=False),
        sa.Column("timezone", sa.Text(), nullable=False),
        sa.Column("history_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("history_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cutoff_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("imported", sa.Boolean(), nullable=False),
        sa.Column("progress_at", sa.DateTime(timezone=True)),
        sa.Column("last_contact_at", sa.DateTime(timezone=True)),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["household_id", "run_id"], ["ingestion_runs.household_id", "ingestion_runs.run_id"], ondelete="CASCADE"),
    )


def downgrade():
    op.drop_table("simulations")
