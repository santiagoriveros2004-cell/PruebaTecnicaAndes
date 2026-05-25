"""Herramientas de acceso a datos para el agente IA."""
import re
from typing import Any

import sqlparse
from sqlalchemy import text
from sqlalchemy.orm import Session

from src.ai.prompts import SCHEMA_DESCRIPTION

# Tablas/vistas a las que el agente tiene permitido consultar
ALLOWED_TABLES = frozenset({
    "dim_channel",
    "dim_channel_rate",
    "dim_customer",
    "fact_campaign_performance",
    "v_campaign_kpis",
})

# Palabras clave que indican mutación — nunca deben aparecer
FORBIDDEN_KEYWORDS = frozenset({
    "insert", "update", "delete", "drop", "truncate", "alter",
    "create", "grant", "revoke", "copy", "vacuum", "analyze",
    "do", "call", "execute",
})


def get_schema_description() -> str:
    return SCHEMA_DESCRIPTION


def validate_sql(sql: str) -> tuple[bool, str]:
    """Valida que el SQL sea un SELECT seguro.

    Retorna (is_valid, reason_if_invalid).
    """
    if not sql or not sql.strip():
        return False, "SQL vacío"

    # Normalizar: quitar comentarios y espacios extra
    clean_sql = re.sub(r"--[^\n]*", " ", sql)
    clean_sql = re.sub(r"/\*.*?\*/", " ", clean_sql, flags=re.DOTALL)
    clean_sql = clean_sql.strip().rstrip(";")

    # Verificar que no haya múltiples statements
    statements = [s for s in sqlparse.split(clean_sql) if s.strip()]
    if len(statements) > 1:
        return False, f"Múltiples statements detectados: {len(statements)}"

    parsed = sqlparse.parse(clean_sql)
    if not parsed:
        return False, "No se pudo parsear el SQL"

    stmt = parsed[0]
    stmt_type = stmt.get_type()

    # Solo permitir SELECT o None 
    if stmt_type not in ("SELECT", None):
        return False, f"Tipo de statement no permitido: {stmt_type}"

    # Verificar que no empiece con una palabra prohibida
    first_token = clean_sql.lower().split()[0] if clean_sql.strip() else ""
    if first_token in FORBIDDEN_KEYWORDS:
        return False, f"Palabra clave prohibida al inicio: {first_token}"

    # Verificar keywords prohibidas en todo el SQL
    sql_lower = clean_sql.lower()
    for kw in FORBIDDEN_KEYWORDS:
        # Buscar como palabra completa (evitar falsos positivos)
        if re.search(rf"\b{kw}\b", sql_lower):
            return False, f"Keyword prohibida detectada: {kw.upper()}"

    # Verificar que no accede a tablas de sistema
    if "pg_" in sql_lower or "information_schema" in sql_lower:
        return False, "Acceso a tablas de sistema no permitido"

    return True, ""


def inject_limit(sql: str, max_rows: int = 1000) -> str:
    """Agrega LIMIT si el SQL no lo tiene."""
    clean = sql.strip().rstrip(";")
    if not re.search(r"\blimit\b", clean, re.IGNORECASE):
        clean = f"{clean}\nLIMIT {max_rows}"
    return clean


def execute_readonly_sql(
    session: Session,
    sql: str,
) -> tuple[list[dict[str, Any]], str | None]:
    """Ejecuta una consulta SQL de solo lectura.

    Retorna (rows, error_message). Si hay error, rows es [] y error_message tiene el detalle.
    """
    is_valid, reason = validate_sql(sql)
    if not is_valid:
        return [], f"SQL rechazado por validador: {reason}"

    safe_sql = inject_limit(sql)

    try:
        result = session.execute(text(safe_sql))
        columns = list(result.keys())
        rows = []
        for row in result.fetchall():
            rows.append({
                col: (float(val) if hasattr(val, "__float__") and val is not None else val)
                for col, val in zip(columns, row)
            })
        return rows, None
    except Exception as e:
        return [], f"Error al ejecutar SQL: {str(e)[:500]}"
