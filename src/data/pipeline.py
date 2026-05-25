"""Pipeline de ingesta, gobernanza y actualización de históricos.

Flujo por fuente:
  1. Leer archivo → parsear fila a fila (captura errores por fila, no aborta todo)
  2. Validar con Pydantic (fecha, amount, channel)
  3. Normalizar canal
  4. Calcular source_hash para deduplicación
  5. INSERT staging (ON CONFLICT DO NOTHING → idempotente)
  6. Agregar staging → UPSERT fact_campaign_performance
  7. Retornar ValidationReport
"""
import csv
import hashlib
import json
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from src.data.models import (
    DimChannel,
    DimChannelRate,
    FactCampaignPerformance,
    GovernanceRejectionLog,
    StgAdspendRaw,
    StgSalesRaw,
)
from src.data.validator import (
    CHANNEL_NORMALIZATION_MAP,
    RawAdSpendRow,
    RawSaleRow,
    ValidationReport,
    normalize_channel,
)


# Helpers

def _hash_row(data: dict[str, Any]) -> str:
    """SHA-256 de la representación canónica del dict — sin `ingested_at`."""
    canonical = json.dumps(
        {k: str(v) for k, v in sorted(data.items()) if k != "ingested_at"},
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _get_or_create_channel(session: Session, channel_code: str) -> int:
    """Devuelve channel_id para un código canónico, creándolo si no existe."""
    ch = session.query(DimChannel).filter_by(channel_code=channel_code).first()
    if ch is None:
        ch = DimChannel(
            channel_code=channel_code,
            channel_display_name=channel_code.title().replace("_", " "),
        )
        session.add(ch)
        session.flush()
    return ch.channel_id


def _log_rejection(
    session: Session,
    source: str,
    raw: dict[str, Any],
    reason: str,
    detail: str | None = None,
) -> None:
    session.add(
        GovernanceRejectionLog(
            source=source,
            raw_data=json.dumps({k: str(v) for k, v in raw.items()}, default=str),
            rejection_reason=reason,
            rejection_detail=detail,
        )
    )


# Ingesta de ventas — Fuente A (CSV)

def ingest_sales(session: Session, csv_path: Path) -> ValidationReport:
    """Ingesta idempotente de ventas desde CSV.

    Campos requeridos: transaction_id, customer_id, amount, transaction_date, channel
    """
    report = ValidationReport(source="sales")
    seen_hashes: set[str] = set()  # deduplicación en memoria (mismo batch)

    with csv_path.open(newline="") as f:
        reader = csv.DictReader(f)
        for raw in reader:
            report.rows_processed += 1

            # 1. Parsear amount a Decimal
            try:
                raw["amount"] = Decimal(str(raw.get("amount", "")))
            except (InvalidOperation, Exception):
                _log_rejection(session, "sales", raw, "type_error", f"amount inválido: {raw.get('amount')}")
                report.add_rejection(raw, "type_error", f"amount={raw.get('amount')}")
                continue

            # 2. Parsear fecha
            try:
                from datetime import date as _date
                raw["transaction_date"] = _date.fromisoformat(str(raw.get("transaction_date", "")))
            except Exception as e:
                _log_rejection(session, "sales", raw, "type_error", str(e))
                report.add_rejection(raw, "type_error", str(e))
                continue

            # 3. Validar con Pydantic
            try:
                validated = RawSaleRow(**raw)
            except Exception as e:
                errors = e.errors() if hasattr(e, "errors") else [{"type": str(e)}]
                for err in errors:
                    msg = str(err.get("msg", ""))
                    if "futura" in msg or "future" in msg:
                        reason = "future_date"
                    elif "negativo" in msg or "negative" in msg:
                        reason = "negative_amount"
                    else:
                        reason = err.get("type", "validation_error")
                    _log_rejection(session, "sales", raw, reason, msg)
                    report.add_rejection(raw, reason, msg)
                continue

            # 4. Normalizar canal
            channel_code = normalize_channel(validated.channel)
            if channel_code is None:
                _log_rejection(session, "sales", raw, "unknown_channel", f"canal desconocido: {validated.channel}")
                report.add_rejection(raw, "unknown_channel", validated.channel)
                continue

            if channel_code != (validated.channel or "").strip():
                report.rows_normalized += 1

            # 5. Hash para deduplicación
            hash_input = {
                "transaction_id": validated.transaction_id,
                "amount": str(validated.amount),
                "transaction_date": validated.transaction_date.isoformat(),
                "channel": channel_code,
            }
            source_hash = _hash_row(hash_input)

            # 6. Insertar en staging (ON CONFLICT → skip duplicados)
            if source_hash in seen_hashes:
                _log_rejection(session, "sales", raw, "duplicate", f"hash={source_hash[:16]}")
                report.add_rejection(raw, "duplicate", "transaction ya procesada (batch)")
                continue

            existing = session.query(StgSalesRaw).filter_by(source_hash=source_hash).first()
            if existing:
                _log_rejection(session, "sales", raw, "duplicate", f"hash={source_hash[:16]}")
                report.add_rejection(raw, "duplicate", "transaction ya procesada (BD)")
                continue

            seen_hashes.add(source_hash)
            channel_id = _get_or_create_channel(session, channel_code)

            stg = StgSalesRaw(
                transaction_id=validated.transaction_id,
                customer_id=validated.customer_id,
                amount=validated.amount,
                transaction_date=validated.transaction_date,
                channel_raw=validated.channel,
                channel_normalized=channel_code,
                source_hash=source_hash,
            )
            session.add(stg)
            report.rows_inserted += 1

    session.flush()

    # 7. Agregar staging → UPSERT fact
    _refresh_fact_from_staging(session, source="sales")
    session.commit()

    return report


# Ingesta de ad-spend — Fuente B (JSON)

def ingest_adspend(session: Session, json_path: Path) -> ValidationReport:
    """Ingesta idempotente de inversión publicitaria desde JSON."""
    report = ValidationReport(source="adspend")
    seen_hashes: set[str] = set()

    raw_list: list[dict] = json.loads(json_path.read_text())

    for raw in raw_list:
        report.rows_processed += 1

        # Normalizar tipos antes de validar
        if raw.get("cost") is None:
            _log_rejection(session, "adspend", raw, "null_required_field", "cost es null")
            report.add_rejection(raw, "null_required_field", "cost=null")
            continue

        try:
            raw["cost"] = Decimal(str(raw["cost"]))
        except (InvalidOperation, Exception):
            _log_rejection(session, "adspend", raw, "type_error", f"cost inválido: {raw.get('cost')}")
            report.add_rejection(raw, "type_error", str(raw.get("cost")))
            continue

        try:
            from datetime import date as _date
            raw["ad_date"] = _date.fromisoformat(str(raw.get("date", raw.get("ad_date", ""))))
        except Exception as e:
            _log_rejection(session, "adspend", raw, "type_error", str(e))
            report.add_rejection(raw, "type_error", str(e))
            continue

        raw.setdefault("impressions", 0)
        raw.setdefault("clicks", 0)

        try:
            validated = RawAdSpendRow(
                ad_date=raw["ad_date"],
                channel=raw.get("channel"),
                cost=raw["cost"],
                impressions=int(raw.get("impressions", 0)),
                clicks=int(raw.get("clicks", 0)),
            )
        except Exception as e:
            errors = e.errors() if hasattr(e, "errors") else [{"type": str(e)}]
            for err in errors:
                msg = str(err.get("msg", ""))
                if "futura" in msg or "future" in msg:
                    reason = "future_date"
                elif "negativo" in msg or "negative" in msg:
                    reason = "negative_impressions" if "impressions" in msg else "negative_amount"
                else:
                    reason = err.get("type", "validation_error")
                _log_rejection(session, "adspend", raw, reason, msg)
                report.add_rejection(raw, reason, msg)
            continue

        # Warn lógica: clicks > impressions (no rechaza)
        if validated.clicks > validated.impressions > 0:
            report.rows_warned += 1

        channel_code = normalize_channel(validated.channel)
        if channel_code is None:
            _log_rejection(session, "adspend", raw, "unknown_channel", f"canal desconocido: {validated.channel}")
            report.add_rejection(raw, "unknown_channel", validated.channel)
            continue

        if channel_code != (validated.channel or "").strip():
            report.rows_normalized += 1

        hash_input = {
            "ad_date": validated.ad_date.isoformat(),
            "channel": channel_code,
            "cost": str(validated.cost),
            "impressions": str(validated.impressions),
            "clicks": str(validated.clicks),
        }
        source_hash = _hash_row(hash_input)

        if source_hash in seen_hashes:
            _log_rejection(session, "adspend", raw, "duplicate", f"hash={source_hash[:16]}")
            report.add_rejection(raw, "duplicate", "registro ya procesado (batch)")
            continue

        existing = session.query(StgAdspendRaw).filter_by(source_hash=source_hash).first()
        if existing:
            _log_rejection(session, "adspend", raw, "duplicate", f"hash={source_hash[:16]}")
            report.add_rejection(raw, "duplicate", "registro ya procesado (BD)")
            continue

        seen_hashes.add(source_hash)

        _get_or_create_channel(session, channel_code)

        stg = StgAdspendRaw(
            ad_date=validated.ad_date,
            channel_raw=validated.channel,
            channel_normalized=channel_code,
            cost=validated.cost,
            impressions=validated.impressions,
            clicks=validated.clicks,
            source_hash=source_hash,
        )
        session.add(stg)
        report.rows_inserted += 1

    session.flush()
    _refresh_fact_from_staging(session, source="adspend")
    session.commit()

    return report


# Refresh fact desde staging — UPSERT idempotente

def _refresh_fact_from_staging(session: Session, source: str) -> None:
    """Agrega staging y hace UPSERT en fact_campaign_performance."""

    if source == "sales":
        session.execute(text("""
            INSERT INTO analytics.fact_campaign_performance
                (date_id, channel_id, total_sales, total_transactions, unique_customers)
            SELECT
                s.transaction_date,
                c.channel_id,
                SUM(s.amount),
                COUNT(*),
                COUNT(DISTINCT s.customer_id)
            FROM analytics.stg_sales_raw s
            JOIN analytics.dim_channel c ON c.channel_code = s.channel_normalized
            GROUP BY s.transaction_date, c.channel_id
            ON CONFLICT (date_id, channel_id) DO UPDATE SET
                total_sales        = EXCLUDED.total_sales,
                total_transactions = EXCLUDED.total_transactions,
                unique_customers   = EXCLUDED.unique_customers,
                ingested_at        = now()
        """))

    elif source == "adspend":
        session.execute(text("""
            INSERT INTO analytics.fact_campaign_performance
                (date_id, channel_id, ad_cost, impressions, clicks)
            SELECT
                a.ad_date,
                c.channel_id,
                SUM(a.cost),
                SUM(a.impressions),
                SUM(a.clicks)
            FROM analytics.stg_adspend_raw a
            JOIN analytics.dim_channel c ON c.channel_code = a.channel_normalized
            GROUP BY a.ad_date, c.channel_id
            ON CONFLICT (date_id, channel_id) DO UPDATE SET
                ad_cost    = EXCLUDED.ad_cost,
                impressions = EXCLUDED.impressions,
                clicks     = EXCLUDED.clicks,
                ingested_at = now()
        """))


# SCD2 — upsert de tarifa de canal

def upsert_channel_rate(
    session: Session,
    channel_code: str,
    new_cpc: Decimal,
    effective_date: date,
) -> None:
    """Actualiza el historial SCD2 de tarifas de canal.

    Idempotente: si ya existe una fila con (channel, valid_from), no hace nada.
    Si el CPC difiere del actual: cierra la fila vigente (valid_to = effective_date - 1 día)
    e inserta una nueva con is_current = True.
    Asume que las tarifas se insertan en orden cronológico ascendente.
    """
    from datetime import timedelta

    channel = session.query(DimChannel).filter_by(channel_code=channel_code).first()
    if channel is None:
        raise ValueError(f"Canal desconocido: {channel_code}")

    # Idempotencia: si ya existe esta (canal, valid_from), skip
    existing = (
        session.query(DimChannelRate)
        .filter_by(channel_id=channel.channel_id, valid_from=effective_date)
        .first()
    )
    if existing is not None:
        return

    current = (
        session.query(DimChannelRate)
        .filter_by(channel_id=channel.channel_id, is_current=True)
        .first()
    )

    if current is not None:
        if current.cpc_base == new_cpc:
            return  # sin cambio, no hacer nada

        # Cerrar fila actual solo si valid_from < effective_date
        if current.valid_from < effective_date:
            current.is_current = False
            current.valid_to = effective_date - timedelta(days=1)
            session.flush()

    # Insertar nueva fila vigente
    new_rate = DimChannelRate(
        channel_id=channel.channel_id,
        cpc_base=new_cpc,
        valid_from=effective_date,
        valid_to=None,
        is_current=True,
    )
    session.add(new_rate)
    session.flush()


# Orquestador principal

def run_full_pipeline(
    session: Session,
    sales_csv: Path,
    adspend_json: Path,
) -> dict[str, Any]:
    """Ejecuta ingesta completa de ambas fuentes y retorna reporte consolidado."""
    sales_report = ingest_sales(session, sales_csv)
    adspend_report = ingest_adspend(session, adspend_json)

    return {
        "sales": sales_report.summary(),
        "adspend": adspend_report.summary(),
        "total_rows_processed": sales_report.rows_processed + adspend_report.rows_processed,
        "total_rows_inserted": sales_report.rows_inserted + adspend_report.rows_inserted,
        "total_rows_rejected": sales_report.rows_rejected + adspend_report.rows_rejected,
    }
