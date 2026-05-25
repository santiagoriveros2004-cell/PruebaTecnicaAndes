from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


# Dimensiones

class DimChannel(Base):
    """Catálogo de canales de marketing estandarizados."""

    __tablename__ = "dim_channel"
    __table_args__ = (
        Index("ix_dim_channel_code", "channel_code"),
        {"schema": "analytics"},
    )

    channel_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    channel_code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    channel_display_name: Mapped[str] = mapped_column(String(100), nullable=False)

    rates: Mapped[list["DimChannelRate"]] = relationship(back_populates="channel")
    fact_rows: Mapped[list["FactCampaignPerformance"]] = relationship(back_populates="channel")


class DimChannelRate(Base):
    """SCD Tipo 2 — historial de tarifas base (CPC) por canal.

    Al cambiar una tarifa: cerrar la vigente (valid_to = nuevo valid_from - 1 día,
    is_current = False) e insertar una nueva fila con is_current = True.
    """

    __tablename__ = "dim_channel_rate"
    __table_args__ = (
        UniqueConstraint("channel_id", "valid_from", name="uq_channel_rate_valid_from"),
        Index("ix_channel_rate_current", "channel_id", "is_current"),
        CheckConstraint("cpc_base >= 0", name="ck_cpc_base_positive"),
        CheckConstraint(
            "valid_to IS NULL OR valid_to > valid_from",
            name="ck_valid_to_after_from",
        ),
        {"schema": "analytics"},
    )

    rate_sk: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    channel_id: Mapped[int] = mapped_column(
        ForeignKey("analytics.dim_channel.channel_id", ondelete="RESTRICT"),
        nullable=False,
    )
    cpc_base: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)

    channel: Mapped["DimChannel"] = relationship(back_populates="rates")


class DimCustomer(Base):
    """SCD Tipo 2 ligero — historial de segmento/tier por cliente.

    Mismo patrón que DimChannelRate: cerrar fila actual e insertar nueva al cambiar tier.
    """

    __tablename__ = "dim_customer"
    __table_args__ = (
        UniqueConstraint("customer_id", "valid_from", name="uq_customer_valid_from"),
        Index("ix_customer_current", "customer_id", "is_current"),
        {"schema": "analytics"},
    )

    customer_sk: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(100), nullable=False)
    customer_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    tier: Mapped[str] = mapped_column(String(50), nullable=False, default="STANDARD")
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)


# Tabla de hechos

class FactCampaignPerformance(Base):
    """Granularidad: un registro por (fecha, canal).

    Unifica ventas (Fuente A) e inversión publicitaria (Fuente B).
    UNIQUE(date_id, channel_id) garantiza idempotencia en UPSERT.
    """

    __tablename__ = "fact_campaign_performance"
    __table_args__ = (
        UniqueConstraint("date_id", "channel_id", name="uq_fact_date_channel"),
        Index("ix_fact_date_channel", "date_id", "channel_id"),
        Index("ix_fact_date_id", "date_id"),
        CheckConstraint("total_sales >= 0", name="ck_total_sales_positive"),
        CheckConstraint("ad_cost >= 0", name="ck_ad_cost_positive"),
        CheckConstraint("total_transactions >= 0", name="ck_transactions_positive"),
        CheckConstraint("unique_customers >= 0", name="ck_customers_positive"),
        CheckConstraint("impressions >= 0", name="ck_impressions_positive"),
        CheckConstraint("clicks >= 0", name="ck_clicks_positive"),
        {"schema": "analytics"},
    )

    fact_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    date_id: Mapped[date] = mapped_column(Date, nullable=False)
    channel_id: Mapped[int] = mapped_column(
        ForeignKey("analytics.dim_channel.channel_id", ondelete="RESTRICT"),
        nullable=False,
    )

    # Métricas de ventas (Fuente A)
    total_sales: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    total_transactions: Mapped[int] = mapped_column(nullable=False, default=0)
    unique_customers: Mapped[int] = mapped_column(nullable=False, default=0)

    # Métricas de ad-spend (Fuente B)
    ad_cost: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    impressions: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    clicks: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)

    ingested_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)

    channel: Mapped["DimChannel"] = relationship(back_populates="fact_rows")


# Staging 

class StgSalesRaw(Base):
    """Staging de ventas crudas — Fuente A.

    source_hash evita reinsertar la misma fila si se re-procesa el archivo.
    """

    __tablename__ = "stg_sales_raw"
    __table_args__ = (
        Index("ix_stg_sales_hash", "source_hash"),
        Index("ix_stg_sales_date", "transaction_date"),
        {"schema": "analytics"},
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    transaction_id: Mapped[str] = mapped_column(String(100), nullable=False)
    customer_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    transaction_date: Mapped[date] = mapped_column(Date, nullable=False)
    channel_raw: Mapped[str | None] = mapped_column(String(100), nullable=True)
    channel_normalized: Mapped[str | None] = mapped_column(String(50), nullable=True)
    source_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)


class StgAdspendRaw(Base):
    """Staging de inversión publicitaria cruda — Fuente B."""

    __tablename__ = "stg_adspend_raw"
    __table_args__ = (
        Index("ix_stg_adspend_hash", "source_hash"),
        Index("ix_stg_adspend_date", "ad_date"),
        {"schema": "analytics"},
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ad_date: Mapped[date] = mapped_column(Date, nullable=False)
    channel_raw: Mapped[str | None] = mapped_column(String(100), nullable=True)
    channel_normalized: Mapped[str | None] = mapped_column(String(50), nullable=True)
    cost: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    impressions: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    clicks: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    source_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)



class GovernanceRejectionLog(Base):
    """Registro de filas rechazadas durante la ingesta con motivo de rechazo."""

    __tablename__ = "governance_rejection_log"
    __table_args__ = (
        Index("ix_rejection_source", "source"),
        Index("ix_rejection_reason", "rejection_reason"),
        {"schema": "analytics"},
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False)  # 'sales' | 'adspend'
    raw_data: Mapped[str] = mapped_column(Text, nullable=False)       # JSON de la fila original
    rejection_reason: Mapped[str] = mapped_column(String(100), nullable=False)
    rejection_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    ingested_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)
