"""Script de semilla: genera los archivos y los ingesta en la BD.
"""
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

# Asegurar que src/ esté en el path
sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts.seed_data import generate_sales, generate_adspend  # noqa: E402
from src.db import SessionLocal  # noqa: E402
from src.data.pipeline import run_full_pipeline, upsert_channel_rate  # noqa: E402

DATA_DIR = Path(__file__).parent.parent / "data"

# Tarifas SCD2 de semilla — dos cambios por canal para mostrar historial
SCD2_RATES = [
    # (channel_code, cpc_base, effective_date)
    ("FACEBOOK", Decimal("0.30"), date(date.today().year, 1, 1)),
    ("FACEBOOK", Decimal("0.35"), date(date.today().year, 3, 15)),
    ("GOOGLE",   Decimal("0.55"), date(date.today().year, 1, 1)),
    ("GOOGLE",   Decimal("0.62"), date(date.today().year, 4, 1)),
    ("INSTAGRAM",Decimal("0.22"), date(date.today().year, 1, 1)),
    ("TIKTOK",   Decimal("0.18"), date(date.today().year, 1, 1)),
    ("EMAIL",    Decimal("0.05"), date(date.today().year, 1, 1)),
]


def main() -> None:
    # 1. Generar archivos si no existen
    if not (DATA_DIR / "sales_seed.csv").exists():
        generate_sales()
    if not (DATA_DIR / "adspend_seed.json").exists():
        generate_adspend()

    # 2. Insertar historial de tarifas SCD2 — una sesión por tarifa para aislar errores
    print("Insertando tarifas SCD2...")
    for channel_code, cpc, eff_date in SCD2_RATES:
        with SessionLocal() as session:
            try:
                upsert_channel_rate(session, channel_code, cpc, eff_date)
                session.commit()
                print(f"  OK tarifa {channel_code} {eff_date} cpc={cpc}")
            except Exception as e:
                session.rollback()
                print(f"  SKIP tarifa {channel_code} {eff_date}: {e}")

    # 3. Ejecutar pipeline de ingesta
    with SessionLocal() as session:
        print("Ejecutando pipeline de ingesta...")
        report = run_full_pipeline(
            session,
            sales_csv=DATA_DIR / "sales_seed.csv",
            adspend_json=DATA_DIR / "adspend_seed.json",
        )

        print("\n=== Reporte de ingesta ===")
        import json
        print(json.dumps(report, indent=2, default=str))
        print("\nSeed completado.")


if __name__ == "__main__":
    main()
