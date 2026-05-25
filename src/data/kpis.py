"""Funciones de consulta directa de KPIs desde la vista v_campaign_kpis."""
from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session


def get_kpis_snapshot(
    session: Session,
    date_from: date | None = None,
    date_to: date | None = None,
    channel_code: str | None = None,
) -> list[dict[str, Any]]:
    """Consulta KPIs desde v_campaign_kpis con filtros opcionales."""
    filters = []
    params: dict[str, Any] = {}

    if date_from:
        filters.append("date_id >= :date_from")
        params["date_from"] = date_from
    if date_to:
        filters.append("date_id <= :date_to")
        params["date_to"] = date_to
    if channel_code:
        filters.append("channel_code = :channel_code")
        params["channel_code"] = channel_code.upper()

    where = ("WHERE " + " AND ".join(filters)) if filters else ""

    sql = f"""
        SELECT
            channel_code,
            MIN(date_id)          AS date_from,
            MAX(date_id)          AS date_to,
            COUNT(*)              AS days_with_data,
            SUM(total_sales)      AS total_sales,
            SUM(ad_cost)          AS total_ad_cost,
            SUM(total_transactions) AS total_transactions,
            SUM(unique_customers) AS total_unique_customers,
            SUM(clicks)           AS total_clicks,
            SUM(impressions)      AS total_impressions,
            ROUND(AVG(roi), 4)    AS avg_roi,
            ROUND(AVG(cac), 4)    AS avg_cac,
            ROUND(AVG(conversion_rate), 6) AS avg_conversion_rate,
            ROUND(AVG(ctr), 6)    AS avg_ctr
        FROM analytics.v_campaign_kpis
        {where}
        GROUP BY channel_code
        ORDER BY total_sales DESC
    """  

    result = session.execute(text(sql), params)
    columns = list(result.keys())
    rows = []
    for row in result.fetchall():
        rows.append({
            col: (float(val) if hasattr(val, "__float__") and val is not None else val)
            for col, val in zip(columns, row)
        })
    return rows


def get_kpis_daily(
    session: Session,
    date_from: date | None = None,
    date_to: date | None = None,
    channel_code: str | None = None,
) -> list[dict[str, Any]]:
    """Devuelve KPIs diarios sin agregar, para análisis de tendencias."""
    filters = []
    params: dict[str, Any] = {}

    if date_from:
        filters.append("date_id >= :date_from")
        params["date_from"] = date_from
    if date_to:
        filters.append("date_id <= :date_to")
        params["date_to"] = date_to
    if channel_code:
        filters.append("channel_code = :channel_code")
        params["channel_code"] = channel_code.upper()

    where = ("WHERE " + " AND ".join(filters)) if filters else ""

    sql = f"""
        SELECT date_id, channel_code, total_sales, ad_cost,
               total_transactions, unique_customers, clicks, impressions,
               roi, cac, conversion_rate, ctr
        FROM analytics.v_campaign_kpis
        {where}
        ORDER BY date_id DESC, channel_code
        LIMIT 1000
    """  

    result = session.execute(text(sql), params)
    columns = list(result.keys())
    rows = []
    for row in result.fetchall():
        rows.append({
            col: (float(val) if hasattr(val, "__float__") and val is not None else val)
            for col, val in zip(columns, row)
        })
    return rows
