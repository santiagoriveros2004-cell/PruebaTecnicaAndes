import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, field_validator, model_validator

# Mapa de homologación de canales 

CHANNEL_NORMALIZATION_MAP: dict[str, str] = {
    # Facebook
    "facebook": "FACEBOOK",
    "fb ads": "FACEBOOK",
    "fb_ads": "FACEBOOK",
    "facebook ads": "FACEBOOK",
    "facebook_ads": "FACEBOOK",
    "fb": "FACEBOOK",
    # Google
    "google": "GOOGLE",
    "google ads": "GOOGLE",
    "google_ads": "GOOGLE",
    "googleads": "GOOGLE",
    "adwords": "GOOGLE",
    # Instagram
    "instagram": "INSTAGRAM",
    "instagram ads": "INSTAGRAM",
    "instagram_ads": "INSTAGRAM",
    "ig": "INSTAGRAM",
    "ig ads": "INSTAGRAM",
    # TikTok
    "tiktok": "TIKTOK",
    "tik tok": "TIKTOK",
    "tiktok ads": "TIKTOK",
    "tiktok_ads": "TIKTOK",
    # Email
    "email": "EMAIL",
    "email marketing": "EMAIL",
    "email_marketing": "EMAIL",
    "mailing": "EMAIL",
}

_CANONICAL_CHANNELS = {"FACEBOOK", "GOOGLE", "INSTAGRAM", "TIKTOK", "EMAIL"}


def normalize_channel(raw: str | None) -> str | None:
    """Estandariza un nombre de canal a su código canónico.

    Devuelve None si el valor no puede mapearse a ningún canal conocido.
    """
    if raw is None:
        return None
    stripped = raw.strip()
    if stripped in _CANONICAL_CHANNELS:
        return stripped
    return CHANNEL_NORMALIZATION_MAP.get(stripped.lower())



class RawSaleRow(BaseModel):
    transaction_id: str
    customer_id: str | None = None
    amount: Decimal
    transaction_date: date
    channel: str | None = None

    @field_validator("transaction_id")
    @classmethod
    def transaction_id_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("transaction_id no puede estar vacío")
        return v.strip()

    @field_validator("amount")
    @classmethod
    def amount_must_be_positive(cls, v: Decimal) -> Decimal:
        if v < 0:
            raise ValueError(f"amount negativo no permitido: {v}")
        return v

    @field_validator("transaction_date")
    @classmethod
    def date_not_in_future(cls, v: date) -> date:
        today = date.today()
        if v > today:
            raise ValueError(f"fecha futura no permitida: {v} (hoy es {today})")
        return v

    @field_validator("customer_id")
    @classmethod
    def strip_customer_id(cls, v: str | None) -> str | None:
        if v:
            return v.strip() or None
        return None



class RawAdSpendRow(BaseModel):
    ad_date: date
    channel: str | None = None
    cost: Decimal
    impressions: int = 0
    clicks: int = 0

    @field_validator("cost")
    @classmethod
    def cost_must_be_non_negative(cls, v: Decimal) -> Decimal:
        if v < 0:
            raise ValueError(f"cost negativo no permitido: {v}")
        return v

    @field_validator("impressions")
    @classmethod
    def impressions_non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError(f"impressions negativo no permitido: {v}")
        return v

    @field_validator("clicks")
    @classmethod
    def clicks_non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError(f"clicks negativo no permitido: {v}")
        return v

    @field_validator("ad_date")
    @classmethod
    def date_not_in_future(cls, v: date) -> date:
        today = date.today()
        if v > today:
            raise ValueError(f"fecha futura no permitida: {v}")
        return v

    @model_validator(mode="after")
    def clicks_le_impressions(self) -> "RawAdSpendRow":
        """Advertencia lógica: clics no deberían superar impresiones.

        No se rechaza el registro, pero se emite una advertencia.
        """
        if self.clicks > self.impressions > 0:
            # Se deja pasar con advertencia; el pipeline lo registra en el log
            object.__setattr__(self, "_warn_clicks_gt_impressions", True)
        return self



class RejectionEntry(BaseModel):
    source: str
    raw_data: dict[str, Any]
    rejection_reason: str
    rejection_detail: str | None = None


class ValidationReport(BaseModel):
    source: str
    rows_processed: int = 0
    rows_inserted: int = 0
    rows_rejected: int = 0
    rows_normalized: int = 0       # canales que fueron homologados
    rows_warned: int = 0           # filas con advertencia (no rechazadas)
    rejections: list[RejectionEntry] = []

    def add_rejection(
        self,
        raw: dict[str, Any],
        reason: str,
        detail: str | None = None,
    ) -> None:
        self.rows_rejected += 1
        self.rejections.append(
            RejectionEntry(
                source=self.source,
                raw_data=raw,
                rejection_reason=reason,
                rejection_detail=detail,
            )
        )

    def summary(self) -> dict[str, Any]:
        breakdown: dict[str, int] = {}
        for r in self.rejections:
            breakdown[r.rejection_reason] = breakdown.get(r.rejection_reason, 0) + 1
        return {
            "source": self.source,
            "rows_processed": self.rows_processed,
            "rows_inserted": self.rows_inserted,
            "rows_rejected": self.rows_rejected,
            "rows_normalized": self.rows_normalized,
            "rows_warned": self.rows_warned,
            "rejection_breakdown": breakdown,
        }
