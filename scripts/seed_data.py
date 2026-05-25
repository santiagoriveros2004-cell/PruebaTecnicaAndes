"""Generador del seed pero con datos sin limpiar.

Ejecutar: python scripts/seed_data.py
Salida: data/sales_seed.csv y data/adspend_seed.json
"""
import csv
import json
import random
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

random.seed(42)

DATA_DIR = Path(__file__).parent.parent / "data"
DATA_DIR.mkdir(exist_ok=True)

TODAY = date.today()
START_DATE = TODAY - timedelta(days=90)

CANONICAL_CHANNELS = ["FACEBOOK", "GOOGLE", "INSTAGRAM", "TIKTOK", "EMAIL"]

# Nombres sucios por canal — usados para demostrar la homologación
DIRTY_CHANNEL_ALIASES: dict[str, list[str]] = {
    "FACEBOOK":  ["Facebook", "fb ads", "facebook_ads", "FB Ads", "FACEBOOK"],
    "GOOGLE":    ["Google", "google ads", "Google Ads", "google", "GOOGLE"],
    "INSTAGRAM": ["Instagram", "IG", "ig", "instagram_ads", "INSTAGRAM"],
    "TIKTOK":    ["tiktok", "Tiktok", "TikTok Ads", "tiktok_ads", "TIKTOK"],
    "EMAIL":     ["email", "Email Marketing", "mailing", "EMAIL"],
}

CUSTOMERS = [f"CUST_{i:04d}" for i in range(1, 201)]


def random_date(start: date, end: date) -> date:
    delta = (end - start).days
    return start + timedelta(days=random.randint(0, delta))


def dirty_channel(canonical: str) -> str:
    return random.choice(DIRTY_CHANNEL_ALIASES[canonical])


# ---------------------------------------------------------------------------
# Fuente A — sales_seed.csv
# ---------------------------------------------------------------------------

def generate_sales() -> None:
    rows: list[dict] = []

    # 450 ventas limpias
    for _ in range(450):
        channel = random.choice(CANONICAL_CHANNELS)
        rows.append({
            "transaction_id": str(uuid4()),
            "customer_id": random.choice(CUSTOMERS),
            "amount": round(random.uniform(10, 500), 2),
            "transaction_date": random_date(START_DATE, TODAY).isoformat(),
            "channel": dirty_channel(channel),   # mayoría ya son alias sucios
        })

    # 8 filas con nombre de canal muy sucios (alias raros)
    for raw_alias in ["FB Ads", "facebook_ads", "google", "IG", "Tiktok",
                      "Email Marketing", "adwords", "googleads"]:
        rows.append({
            "transaction_id": str(uuid4()),
            "customer_id": random.choice(CUSTOMERS),
            "amount": round(random.uniform(20, 300), 2),
            "transaction_date": random_date(START_DATE, TODAY).isoformat(),
            "channel": raw_alias,
        })

    # 5 filas con amount negativo
    for _ in range(5):
        rows.append({
            "transaction_id": str(uuid4()),
            "customer_id": random.choice(CUSTOMERS),
            "amount": round(random.uniform(-200, -10), 2),
            "transaction_date": random_date(START_DATE, TODAY).isoformat(),
            "channel": dirty_channel(random.choice(CANONICAL_CHANNELS)),
        })

    # 4 filas con fecha futura
    for _ in range(4):
        rows.append({
            "transaction_id": str(uuid4()),
            "customer_id": random.choice(CUSTOMERS),
            "amount": round(random.uniform(10, 400), 2),
            "transaction_date": (TODAY + timedelta(days=random.randint(1, 30))).isoformat(),
            "channel": dirty_channel(random.choice(CANONICAL_CHANNELS)),
        })

    # 6 filas duplicadas (mismo transaction_id que una fila ya existente)
    for dup in random.sample(rows[:50], 6):
        rows.append({**dup})

    # 3 filas con customer_id nulo
    for _ in range(3):
        rows.append({
            "transaction_id": str(uuid4()),
            "customer_id": "",
            "amount": round(random.uniform(10, 300), 2),
            "transaction_date": random_date(START_DATE, TODAY).isoformat(),
            "channel": dirty_channel(random.choice(CANONICAL_CHANNELS)),
        })

    # 2 filas con amount no numérico
    for bad_val in ["N/A", "PENDIENTE"]:
        rows.append({
            "transaction_id": str(uuid4()),
            "customer_id": random.choice(CUSTOMERS),
            "amount": bad_val,
            "transaction_date": random_date(START_DATE, TODAY).isoformat(),
            "channel": dirty_channel(random.choice(CANONICAL_CHANNELS)),
        })

    random.shuffle(rows)

    out = DATA_DIR / "sales_seed.csv"
    with out.open("w", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=["transaction_id", "customer_id", "amount", "transaction_date", "channel"]
        )
        writer.writeheader()
        writer.writerows(rows)

    print(f"sales_seed.csv: {len(rows)} filas → {out}")


# ---------------------------------------------------------------------------
# Fuente B — adspend_seed.json
# ---------------------------------------------------------------------------

def generate_adspend() -> None:
    records: list[dict] = []

    # Parámetros de inversión diaria realista por canal
    channel_config = {
        "FACEBOOK":  {"cost_range": (50, 200),   "impression_mult": 5000, "click_rate": 0.015},
        "GOOGLE":    {"cost_range": (80, 300),   "impression_mult": 8000, "click_rate": 0.035},
        "INSTAGRAM": {"cost_range": (30, 120),   "impression_mult": 3000, "click_rate": 0.010},
        "TIKTOK":    {"cost_range": (20, 90),    "impression_mult": 6000, "click_rate": 0.008},
        "EMAIL":     {"cost_range": (5, 40),     "impression_mult": 1000, "click_rate": 0.050},
    }

    # ~270 registros limpios (90 días × 3 canales activos)
    active_channels = ["FACEBOOK", "GOOGLE", "INSTAGRAM"]
    for i in range(90):
        current_date = START_DATE + timedelta(days=i)
        for channel in active_channels:
            cfg = channel_config[channel]
            cost = round(random.uniform(*cfg["cost_range"]), 2)
            impressions = int(cost * cfg["impression_mult"] * random.uniform(0.8, 1.2))
            clicks = int(impressions * cfg["click_rate"] * random.uniform(0.7, 1.3))
            records.append({
                "date": current_date.isoformat(),
                "channel": dirty_channel(channel),
                "cost": cost,
                "impressions": impressions,
                "clicks": clicks,
            })

    # 5 registros con impressions negativo
    for _ in range(5):
        records.append({
            "date": random_date(START_DATE, TODAY).isoformat(),
            "channel": dirty_channel("FACEBOOK"),
            "cost": round(random.uniform(10, 100), 2),
            "impressions": -random.randint(100, 5000),
            "clicks": random.randint(10, 500),
        })

    # 3 registros con clicks > impressions (incoherencia lógica → warn, no reject)
    for _ in range(3):
        imp = random.randint(100, 1000)
        records.append({
            "date": random_date(START_DATE, TODAY).isoformat(),
            "channel": dirty_channel("GOOGLE"),
            "cost": round(random.uniform(10, 100), 2),
            "impressions": imp,
            "clicks": imp + random.randint(1, 200),
        })

    # 4 registros con fecha futura
    for _ in range(4):
        records.append({
            "date": (TODAY + timedelta(days=random.randint(1, 30))).isoformat(),
            "channel": dirty_channel("INSTAGRAM"),
            "cost": round(random.uniform(10, 80), 2),
            "impressions": random.randint(1000, 5000),
            "clicks": random.randint(10, 200),
        })

    # 6 registros duplicados (misma fecha+canal que un registro existente)
    for dup in random.sample(records[:30], 6):
        records.append({**dup})

    # 2 registros con cost null
    for _ in range(2):
        records.append({
            "date": random_date(START_DATE, TODAY).isoformat(),
            "channel": dirty_channel("TIKTOK"),
            "cost": None,
            "impressions": random.randint(500, 3000),
            "clicks": random.randint(5, 100),
        })

    random.shuffle(records)

    out = DATA_DIR / "adspend_seed.json"
    out.write_text(json.dumps(records, indent=2, default=str))
    print(f"adspend_seed.json: {len(records)} registros → {out}")


if __name__ == "__main__":
    generate_sales()
    generate_adspend()
    print("Seed data generado en ./data/")
