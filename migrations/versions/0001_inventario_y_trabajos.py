"""inventario y trabajos."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = ("olt_api",)
depends_on = None


def upgrade() -> None:
    op.create_table(
        "olts",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("platform", sa.String(), nullable=False),
        sa.Column("host", sa.String(), nullable=False),
        sa.Column("port", sa.BigInteger(), nullable=False),
        sa.Column("username", sa.String(), nullable=False),
        sa.Column("password_encrypted", sa.String(), nullable=False),
        sa.Column("product", sa.String(), nullable=True),
        sa.Column("software_version", sa.String(), nullable=True),
        sa.Column("patch", sa.String(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_olts")),
        sa.UniqueConstraint("host", "port", name=op.f("uq_olts_host_port")),
        sa.UniqueConstraint("name", name=op.f("uq_olts_name")),
    )
    op.create_table(
        "jobs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("olt_id", sa.BigInteger(), nullable=False),
        sa.Column("onu_id", sa.BigInteger(), nullable=True),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="queued", nullable=False),
        sa.Column("queue_job_id", sa.BigInteger(), nullable=True),
        sa.Column("error_code", sa.String(), nullable=True),
        sa.Column("error_detail", sa.String(), nullable=True),
        sa.Column(
            "warnings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["olt_id"], ["olts.id"], name=op.f("fk_jobs_olt_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_jobs")),
    )
    op.create_index(
        "ix_jobs_active",
        "jobs",
        ["olt_id"],
        unique=False,
        postgresql_where=sa.text("finished_at IS NULL"),
    )
    op.create_index(
        "uq_jobs_queued",
        "jobs",
        ["olt_id", "kind", "onu_id"],
        unique=True,
        postgresql_where=sa.text("status = 'queued'"),
        postgresql_nulls_not_distinct=True,
    )
    op.create_table(
        "onus",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("olt_id", sa.BigInteger(), nullable=False),
        sa.Column("serial_number", sa.String(), nullable=False),
        sa.Column("frame", sa.BigInteger(), nullable=False),
        sa.Column("slot", sa.BigInteger(), nullable=False),
        sa.Column("port", sa.BigInteger(), nullable=False),
        sa.Column("onu_id", sa.BigInteger(), nullable=False),
        sa.Column("run_state", sa.String(length=10), nullable=False),
        sa.Column("model", sa.String(), nullable=True),
        sa.Column("description", sa.String(), nullable=True),
        sa.Column("distance_m", sa.BigInteger(), nullable=True),
        sa.Column("onu_rx_dbm", sa.Double(), nullable=True),
        sa.Column("onu_tx_dbm", sa.Double(), nullable=True),
        sa.Column("last_up_at", sa.DateTime(), nullable=True),
        sa.Column("last_down_at", sa.DateTime(), nullable=True),
        sa.Column("last_down_cause", sa.String(), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["olt_id"], ["olts.id"], name=op.f("fk_onus_olt_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_onus")),
        sa.UniqueConstraint("olt_id", "serial_number", name=op.f("uq_onus_olt_id_serial_number")),
    )
    op.create_index(
        op.f("ix_onus_olt_id_frame_slot_port_onu_id"),
        "onus",
        ["olt_id", "frame", "slot", "port", "onu_id"],
        unique=False,
    )
    op.create_index(op.f("ix_onus_serial_number"), "onus", ["serial_number"], unique=False)
    op.create_table(
        "unconfigured_onus",
        sa.Column("olt_id", sa.BigInteger(), nullable=False),
        sa.Column("serial_number", sa.String(), nullable=False),
        sa.Column("frame", sa.BigInteger(), nullable=False),
        sa.Column("slot", sa.BigInteger(), nullable=False),
        sa.Column("port", sa.BigInteger(), nullable=False),
        sa.Column("vendor_id", sa.String(), nullable=True),
        sa.Column("model", sa.String(), nullable=True),
        sa.Column("software_version", sa.String(), nullable=True),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["olt_id"], ["olts.id"], name=op.f("fk_unconfigured_onus_olt_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("olt_id", "serial_number", name=op.f("pk_unconfigured_onus")),
    )
    op.create_table(
        "onu_signal_readings",
        sa.Column("id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("onu_rx_dbm", sa.Double(), nullable=True),
        sa.Column("onu_tx_dbm", sa.Double(), nullable=True),
        sa.Column("olt_rx_dbm", sa.Double(), nullable=True),
        sa.Column("temperature_c", sa.Double(), nullable=True),
        sa.Column("voltage_v", sa.Double(), nullable=True),
        sa.Column("bias_current_ma", sa.Double(), nullable=True),
        sa.Column("distance_m", sa.BigInteger(), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["id"], ["onus.id"], name=op.f("fk_onu_signal_readings_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_onu_signal_readings")),
    )


def downgrade() -> None:
    op.drop_table("onu_signal_readings")
    op.drop_table("unconfigured_onus")
    op.drop_index(op.f("ix_onus_serial_number"), table_name="onus")
    op.drop_index(op.f("ix_onus_olt_id_frame_slot_port_onu_id"), table_name="onus")
    op.drop_table("onus")
    op.drop_index(
        "uq_jobs_queued",
        table_name="jobs",
        postgresql_where=sa.text("status = 'queued'"),
        postgresql_nulls_not_distinct=True,
    )
    op.drop_index(
        "ix_jobs_active", table_name="jobs", postgresql_where=sa.text("finished_at IS NULL")
    )
    op.drop_table("jobs")
    op.drop_table("olts")
