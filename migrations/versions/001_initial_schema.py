"""Initial schema — todas las tablas del modelo dimensional

Revision ID: 001
Revises:
Create Date: 2026-05-23
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS analytics")

    # dim_channel
    op.create_table(
        "dim_channel",
        sa.Column("channel_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("channel_code", sa.String(50), nullable=False),
        sa.Column("channel_display_name", sa.String(100), nullable=False),
        sa.PrimaryKeyConstraint("channel_id"),
        sa.UniqueConstraint("channel_code"),
        schema="analytics",
    )
    op.create_index("ix_dim_channel_code", "dim_channel", ["channel_code"], schema="analytics")

    # dim_channel_rate — SCD2
    op.create_table(
        "dim_channel_rate",
        sa.Column("rate_sk", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("channel_id", sa.Integer(), nullable=False),
        sa.Column("cpc_base", sa.Numeric(10, 4), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("rate_sk"),
        sa.ForeignKeyConstraint(
            ["channel_id"], ["analytics.dim_channel.channel_id"], ondelete="RESTRICT"
        ),
        sa.UniqueConstraint("channel_id", "valid_from", name="uq_channel_rate_valid_from"),
        sa.CheckConstraint("cpc_base >= 0", name="ck_cpc_base_positive"),
        sa.CheckConstraint("valid_to IS NULL OR valid_to > valid_from", name="ck_valid_to_after_from"),
        schema="analytics",
    )
    op.create_index(
        "ix_channel_rate_current", "dim_channel_rate", ["channel_id", "is_current"], schema="analytics"
    )

    # dim_customer — SCD2 ligero
    op.create_table(
        "dim_customer",
        sa.Column("customer_sk", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("customer_id", sa.String(100), nullable=False),
        sa.Column("customer_name", sa.String(200), nullable=True),
        sa.Column("tier", sa.String(50), nullable=False, server_default="STANDARD"),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("customer_sk"),
        sa.UniqueConstraint("customer_id", "valid_from", name="uq_customer_valid_from"),
        schema="analytics",
    )
    op.create_index(
        "ix_customer_current", "dim_customer", ["customer_id", "is_current"], schema="analytics"
    )

    # fact_campaign_performance
    op.create_table(
        "fact_campaign_performance",
        sa.Column("fact_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("date_id", sa.Date(), nullable=False),
        sa.Column("channel_id", sa.Integer(), nullable=False),
        sa.Column("total_sales", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("total_transactions", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unique_customers", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ad_cost", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("impressions", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("clicks", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("ingested_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("fact_id"),
        sa.ForeignKeyConstraint(
            ["channel_id"], ["analytics.dim_channel.channel_id"], ondelete="RESTRICT"
        ),
        sa.UniqueConstraint("date_id", "channel_id", name="uq_fact_date_channel"),
        sa.CheckConstraint("total_sales >= 0", name="ck_total_sales_positive"),
        sa.CheckConstraint("ad_cost >= 0", name="ck_ad_cost_positive"),
        sa.CheckConstraint("total_transactions >= 0", name="ck_transactions_positive"),
        sa.CheckConstraint("unique_customers >= 0", name="ck_customers_positive"),
        sa.CheckConstraint("impressions >= 0", name="ck_impressions_positive"),
        sa.CheckConstraint("clicks >= 0", name="ck_clicks_positive"),
        schema="analytics",
    )
    op.create_index(
        "ix_fact_date_channel", "fact_campaign_performance", ["date_id", "channel_id"], schema="analytics"
    )
    op.create_index("ix_fact_date_id", "fact_campaign_performance", ["date_id"], schema="analytics")

    # stg_sales_raw
    op.create_table(
        "stg_sales_raw",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("transaction_id", sa.String(100), nullable=False),
        sa.Column("customer_id", sa.String(100), nullable=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("transaction_date", sa.Date(), nullable=False),
        sa.Column("channel_raw", sa.String(100), nullable=True),
        sa.Column("channel_normalized", sa.String(50), nullable=True),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("ingested_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_hash"),
        schema="analytics",
    )
    op.create_index("ix_stg_sales_hash", "stg_sales_raw", ["source_hash"], schema="analytics")
    op.create_index("ix_stg_sales_date", "stg_sales_raw", ["transaction_date"], schema="analytics")

    # stg_adspend_raw
    op.create_table(
        "stg_adspend_raw",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("ad_date", sa.Date(), nullable=False),
        sa.Column("channel_raw", sa.String(100), nullable=True),
        sa.Column("channel_normalized", sa.String(50), nullable=True),
        sa.Column("cost", sa.Numeric(14, 2), nullable=False),
        sa.Column("impressions", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("clicks", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("ingested_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_hash"),
        schema="analytics",
    )
    op.create_index("ix_stg_adspend_hash", "stg_adspend_raw", ["source_hash"], schema="analytics")
    op.create_index("ix_stg_adspend_date", "stg_adspend_raw", ["ad_date"], schema="analytics")

    # governance_rejection_log
    op.create_table(
        "governance_rejection_log",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("raw_data", sa.Text(), nullable=False),
        sa.Column("rejection_reason", sa.String(100), nullable=False),
        sa.Column("rejection_detail", sa.Text(), nullable=True),
        sa.Column("ingested_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        schema="analytics",
    )
    op.create_index(
        "ix_rejection_source", "governance_rejection_log", ["source"], schema="analytics"
    )
    op.create_index(
        "ix_rejection_reason", "governance_rejection_log", ["rejection_reason"], schema="analytics"
    )

    # Seed de dimensión de canales
    op.execute("""
        INSERT INTO analytics.dim_channel (channel_code, channel_display_name) VALUES
        ('FACEBOOK',   'Facebook Ads'),
        ('GOOGLE',     'Google Ads'),
        ('INSTAGRAM',  'Instagram Ads'),
        ('TIKTOK',     'TikTok Ads'),
        ('EMAIL',      'Email Marketing')
        ON CONFLICT (channel_code) DO NOTHING;
    """)


def downgrade() -> None:
    for tbl in [
        "governance_rejection_log",
        "stg_adspend_raw",
        "stg_sales_raw",
        "fact_campaign_performance",
        "dim_customer",
        "dim_channel_rate",
        "dim_channel",
    ]:
        op.drop_table(tbl, schema="analytics")
    op.execute("DROP SCHEMA IF EXISTS analytics CASCADE")
