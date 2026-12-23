"""alta y baja de onus."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _json(name: str) -> sa.Column[object]:
    return sa.Column(name, postgresql.JSONB(none_as_null=True, astext_type=sa.Text()))


def _replace_queued_index(where: str) -> None:
    op.drop_index("uq_jobs_queued", table_name="jobs")
    op.create_index(
        "uq_jobs_queued",
        "jobs",
        ["olt_id", "kind", "onu_id"],
        unique=True,
        postgresql_where=sa.text(where),
        postgresql_nulls_not_distinct=True,
    )


def upgrade() -> None:
    op.add_column(
        "olts",
        sa.Column("write_enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column("audit_events", _json("transcript"))
    op.add_column("jobs", sa.Column("requested_by", sa.BigInteger()))
    op.add_column("jobs", sa.Column("idempotency_key", sa.String()))
    op.add_column("jobs", _json("request"))
    op.add_column("jobs", _json("operation"))
    op.add_column("jobs", _json("plan"))
    op.create_foreign_key(op.f("fk_jobs_requested_by"), "jobs", "users", ["requested_by"], ["id"])
    op.create_unique_constraint(
        op.f("uq_jobs_requested_by_idempotency_key"), "jobs", ["requested_by", "idempotency_key"]
    )
    # Dos altas distintas pueden esperar a la vez en la misma OLT.
    _replace_queued_index("status = 'queued' AND kind IN ('sync_olt', 'measure_signal')")


def downgrade() -> None:
    # Las escrituras no caben en el índice anterior ni las entiende la versión anterior.
    op.execute("DELETE FROM jobs WHERE kind IN ('create_onu', 'delete_onu')")
    _replace_queued_index("status = 'queued'")
    op.drop_constraint(op.f("uq_jobs_requested_by_idempotency_key"), "jobs", type_="unique")
    op.drop_constraint(op.f("fk_jobs_requested_by"), "jobs", type_="foreignkey")
    for column in ("plan", "operation", "request", "idempotency_key", "requested_by"):
        op.drop_column("jobs", column)
    op.drop_column("audit_events", "transcript")
    op.drop_column("olts", "write_enabled")
