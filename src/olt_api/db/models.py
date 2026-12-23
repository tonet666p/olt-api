"""Tablas de la aplicación. Las de la cola las crea y administra Procrastinate."""

from datetime import datetime
from typing import Any, Literal

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    MetaData,
    String,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

JobKind = Literal["sync_olt", "measure_signal", "create_onu", "delete_onu"]
WRITE_KINDS: tuple[JobKind, ...] = ("create_onu", "delete_onu")
JobStatus = Literal["queued", "running", "succeeded", "failed", "unknown"]
RunState = Literal["online", "offline"]
Role = Literal["viewer", "operator", "admin"]
AuditAction = Literal[
    "login",
    "password_change",
    "user_create",
    "user_update",
    "olt_create",
    "olt_update",
    "olt_delete",
    "olt_sync",
    "signal_reading",
    "onu_create",
    "onu_delete",
]
AuditResult = Literal["pending", "succeeded", "failed", "unknown"]


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {  # noqa: RUF012
        datetime: DateTime(timezone=True),
        int: BigInteger,
        JobKind: String(30),
        JobStatus: String(20),
        RunState: String(10),
        Role: String(20),
        AuditAction: String(30),
        AuditResult: String(20),
    }


class Olt(Base):
    __tablename__ = "olts"
    # El mismo equipo registrado dos veces tendría dos sesiones a la vez.
    __table_args__ = (UniqueConstraint("host", "port"),)

    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)
    platform: Mapped[str]
    host: Mapped[str]
    port: Mapped[int]
    username: Mapped[str]
    password_encrypted: Mapped[str]
    write_enabled: Mapped[bool] = mapped_column(server_default=false())
    product: Mapped[str | None]
    software_version: Mapped[str | None]
    patch: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_synced_at: Mapped[datetime | None]


class Onu(Base):
    """ONU autorizada. Se reconoce por OLT y serial; su posición puede cambiar."""

    __tablename__ = "onus"
    __table_args__ = (
        UniqueConstraint("olt_id", "serial_number"),
        Index(None, "olt_id", "frame", "slot", "port", "onu_id"),
    )

    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    olt_id: Mapped[int] = mapped_column(ForeignKey("olts.id", ondelete="CASCADE"))
    serial_number: Mapped[str] = mapped_column(index=True)
    frame: Mapped[int]
    slot: Mapped[int]
    port: Mapped[int]
    onu_id: Mapped[int]
    run_state: Mapped[RunState]
    model: Mapped[str | None]
    description: Mapped[str | None]
    distance_m: Mapped[int | None]
    onu_rx_dbm: Mapped[float | None]
    onu_tx_dbm: Mapped[float | None]
    # Hora local de la OLT: el equipo no informa su zona horaria.
    last_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    last_down_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    last_down_cause: Mapped[str | None]
    last_synced_at: Mapped[datetime]

    signal: Mapped[OnuSignalReading | None] = relationship(lazy="joined", passive_deletes=True)


class OnuSignalReading(Base):
    """Última medición óptica pedida para una ONU."""

    __tablename__ = "onu_signal_readings"

    id: Mapped[int] = mapped_column(
        ForeignKey("onus.id", ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    onu_rx_dbm: Mapped[float | None]
    onu_tx_dbm: Mapped[float | None]
    olt_rx_dbm: Mapped[float | None]
    temperature_c: Mapped[float | None]
    voltage_v: Mapped[float | None]
    bias_current_ma: Mapped[float | None]
    distance_m: Mapped[int | None]
    last_synced_at: Mapped[datetime]


class UnconfiguredOnu(Base):
    """ONU detectada por la OLT que nadie autorizó. Se reemplazan en cada sincronización."""

    __tablename__ = "unconfigured_onus"

    olt_id: Mapped[int] = mapped_column(ForeignKey("olts.id", ondelete="CASCADE"), primary_key=True)
    serial_number: Mapped[str] = mapped_column(primary_key=True)
    frame: Mapped[int]
    slot: Mapped[int]
    port: Mapped[int]
    vendor_id: Mapped[str | None]
    model: Mapped[str | None]
    software_version: Mapped[str | None]
    detected_at: Mapped[datetime | None]
    last_synced_at: Mapped[datetime]


class Job(Base):
    """Trabajo visible para la interfaz. La cola solo guarda su ``id``."""

    __tablename__ = "jobs"
    __table_args__ = (
        # Un segundo clic reutiliza el trabajo que todavía espera su turno.
        Index(
            "uq_jobs_queued",
            "olt_id",
            "kind",
            "onu_id",
            unique=True,
            postgresql_where=text("status = 'queued' AND kind IN ('sync_olt', 'measure_signal')"),
            postgresql_nulls_not_distinct=True,
        ),
        UniqueConstraint("requested_by", "idempotency_key"),
        Index("ix_jobs_active", "olt_id", postgresql_where=text("finished_at IS NULL")),
    )

    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    olt_id: Mapped[int] = mapped_column(ForeignKey("olts.id", ondelete="CASCADE"))
    # Sin clave foránea: el historial se conserva aunque la ONU desaparezca.
    onu_id: Mapped[int | None]
    kind: Mapped[JobKind]
    status: Mapped[JobStatus] = mapped_column(server_default="queued")
    # Vacío hasta que Procrastinate acepta el trabajo.
    queue_job_id: Mapped[int | None]
    # Solo en las escrituras: quién la pidió y con qué clave, para reconocer un doble clic.
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    idempotency_key: Mapped[str | None]
    request: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # ``OnuProvision`` u ``OnuRemoval``, y el ``WritePlan`` que se generó al pedirla.
    operation: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    plan: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # Contraseña PPPoE del alta. Se borra al terminar el trabajo.
    secret_encrypted: Mapped[str | None]
    error_code: Mapped[str | None]
    error_detail: Mapped[str | None]
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class User(Base):
    """Cuenta de la API. Se desactiva en lugar de borrarse, para conservar su historial."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    username: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
    role: Mapped[Role]
    is_active: Mapped[bool] = mapped_column(server_default=true())
    # Va dentro de cada token: al aumentarla, los emitidos antes dejan de valer.
    token_version: Mapped[int] = mapped_column(server_default="0")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AuditEvent(Base):
    """Quién hizo qué. Sobrevive a la OLT y al trabajo que menciona, así que no los referencia."""

    __tablename__ = "audit_events"
    __table_args__ = (
        Index(None, "user_id", "id"),
        Index(None, "olt_id", "id"),
        Index(None, "job_id"),
        # Para contar los intentos fallidos de contraseña en cada inicio de sesión.
        Index(
            "ix_audit_events_failed_passwords",
            "username",
            "source_ip",
            "created_at",
            postgresql_where=text("result = 'failed' AND action IN ('login', 'password_change')"),
        ),
    )

    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # Vacío si el usuario no existe o si se actuó desde la consola del servidor.
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    # El nombre que se escribió, exista o no. Vacío desde la consola del servidor.
    username: Mapped[str | None]
    source_ip: Mapped[str | None]
    action: Mapped[AuditAction]
    result: Mapped[AuditResult]
    error_code: Mapped[str | None]
    olt_id: Mapped[int | None]
    onu_id: Mapped[int | None]
    job_id: Mapped[int | None]
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    # Los que envió el worker. Nulo si la acción no habla con la OLT o no terminó.
    commands: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))
    # Cada comando de escritura con su respuesta, nula si no llegó. Las lecturas no se guardan.
    transcript: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True))
