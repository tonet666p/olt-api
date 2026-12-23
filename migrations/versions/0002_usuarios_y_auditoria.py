"""usuarios y auditoria."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("username", sa.String(), nullable=False),
        sa.Column("password_hash", sa.String(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("token_version", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("username", name=op.f("uq_users_username")),
    )
    op.create_table(
        "audit_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("username", sa.String(), nullable=True),
        sa.Column("source_ip", sa.String(), nullable=True),
        sa.Column("action", sa.String(length=30), nullable=False),
        sa.Column("result", sa.String(length=20), nullable=False),
        sa.Column("error_code", sa.String(), nullable=True),
        sa.Column("olt_id", sa.BigInteger(), nullable=True),
        sa.Column("onu_id", sa.BigInteger(), nullable=True),
        sa.Column("job_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "commands", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_audit_events_user_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_events")),
    )
    op.create_index(
        "ix_audit_events_failed_passwords",
        "audit_events",
        ["username", "source_ip", "created_at"],
        unique=False,
        postgresql_where=sa.text("result = 'failed' AND action IN ('login', 'password_change')"),
    )
    op.create_index(op.f("ix_audit_events_job_id"), "audit_events", ["job_id"], unique=False)
    op.create_index(
        op.f("ix_audit_events_olt_id_id"), "audit_events", ["olt_id", "id"], unique=False
    )
    op.create_index(
        op.f("ix_audit_events_user_id_id"), "audit_events", ["user_id", "id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_audit_events_user_id_id"), table_name="audit_events")
    op.drop_index(op.f("ix_audit_events_olt_id_id"), table_name="audit_events")
    op.drop_index(op.f("ix_audit_events_job_id"), table_name="audit_events")
    op.drop_index(
        "ix_audit_events_failed_passwords",
        table_name="audit_events",
        postgresql_where=sa.text("result = 'failed' AND action IN ('login', 'password_change')"),
    )
    op.drop_table("audit_events")
    op.drop_table("users")
