"""Vista v_campaign_kpis con ROI, CAC y Tasa de Conversión

Revision ID: 002
Revises: 001
Create Date: 2026-05-23
"""
from typing import Sequence, Union

from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE VIEW analytics.v_campaign_kpis AS
        SELECT
            f.fact_id,
            f.date_id,
            c.channel_code,
            c.channel_display_name,
            f.total_sales,
            f.ad_cost,
            f.total_transactions,
            f.unique_customers,
            f.clicks,
            f.impressions,
            f.ingested_at,

            -- ROI = (ventas - costo_ad) / costo_ad  → null si no hay inversión
            CASE
                WHEN f.ad_cost > 0
                THEN ROUND((f.total_sales - f.ad_cost) / f.ad_cost, 4)
            END AS roi,

            -- CAC = costo_ad / clientes únicos  → null si sin clientes
            CASE
                WHEN f.unique_customers > 0
                THEN ROUND(f.ad_cost / f.unique_customers, 4)
            END AS cac,

            -- Tasa de conversión = transacciones / clics  → null si sin clics
            CASE
                WHEN f.clicks > 0
                THEN ROUND(f.total_transactions::numeric / f.clicks, 6)
            END AS conversion_rate,

            -- CTR = clics / impresiones  → null si sin impresiones
            CASE
                WHEN f.impressions > 0
                THEN ROUND(f.clicks::numeric / f.impressions, 6)
            END AS ctr

        FROM analytics.fact_campaign_performance f
        JOIN analytics.dim_channel c USING (channel_id);
    """)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS analytics.v_campaign_kpis")
