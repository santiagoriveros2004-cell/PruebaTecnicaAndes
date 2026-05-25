"""Tests de validación Pydantic y normalización de canales."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from src.data.validator import (
    RawAdSpendRow,
    RawSaleRow,
    normalize_channel,
)


class TestNormalizeChannel:
    def test_canonical_passthrough(self):
        assert normalize_channel("FACEBOOK") == "FACEBOOK"
        assert normalize_channel("GOOGLE") == "GOOGLE"

    def test_aliases(self):
        assert normalize_channel("FB Ads") == "FACEBOOK"
        assert normalize_channel("facebook_ads") == "FACEBOOK"
        assert normalize_channel("google ads") == "GOOGLE"
        assert normalize_channel("IG") == "INSTAGRAM"
        assert normalize_channel("Tiktok") == "TIKTOK"
        assert normalize_channel("mailing") == "EMAIL"

    def test_case_insensitive(self):
        assert normalize_channel("Twitter") is None  # no está en el mapa
        assert normalize_channel("fb ads") == "FACEBOOK"
        assert normalize_channel("Facebook Ads") == "FACEBOOK"

    def test_unknown_returns_none(self):
        assert normalize_channel("Twitter") is None
        assert normalize_channel("") is None
        assert normalize_channel(None) is None


class TestRawSaleRow:
    def test_valid_row(self):
        row = RawSaleRow(
            transaction_id="TXN-001",
            customer_id="CUST-001",
            amount=Decimal("150.00"),
            transaction_date=date.today() - timedelta(days=5),
            channel="FACEBOOK",
        )
        assert row.amount == Decimal("150.00")

    def test_negative_amount_raises(self):
        with pytest.raises(Exception, match="negativo"):
            RawSaleRow(
                transaction_id="TXN-002",
                customer_id="CUST-001",
                amount=Decimal("-50.00"),
                transaction_date=date.today(),
                channel="GOOGLE",
            )

    def test_future_date_raises(self):
        with pytest.raises(Exception, match="futura"):
            RawSaleRow(
                transaction_id="TXN-003",
                customer_id="CUST-001",
                amount=Decimal("100.00"),
                transaction_date=date.today() + timedelta(days=1),
                channel="GOOGLE",
            )

    def test_empty_transaction_id_raises(self):
        with pytest.raises(Exception):
            RawSaleRow(
                transaction_id="  ",
                customer_id="CUST-001",
                amount=Decimal("100.00"),
                transaction_date=date.today(),
                channel="GOOGLE",
            )


class TestRawAdSpendRow:
    def test_valid_row(self):
        row = RawAdSpendRow(
            ad_date=date.today() - timedelta(days=3),
            channel="FACEBOOK",
            cost=Decimal("120.00"),
            impressions=5000,
            clicks=75,
        )
        assert row.clicks == 75

    def test_negative_cost_raises(self):
        with pytest.raises(Exception, match="negativo"):
            RawAdSpendRow(
                ad_date=date.today(),
                channel="GOOGLE",
                cost=Decimal("-30.00"),
                impressions=1000,
                clicks=20,
            )

    def test_negative_impressions_raises(self):
        with pytest.raises(Exception, match="negativo"):
            RawAdSpendRow(
                ad_date=date.today(),
                channel="GOOGLE",
                cost=Decimal("50.00"),
                impressions=-100,
                clicks=5,
            )

    def test_future_date_raises(self):
        with pytest.raises(Exception, match="futura"):
            RawAdSpendRow(
                ad_date=date.today() + timedelta(days=5),
                channel="FACEBOOK",
                cost=Decimal("80.00"),
                impressions=3000,
                clicks=45,
            )

    def test_clicks_gt_impressions_warns_but_passes(self):
        """clicks > impressions no rechaza, solo activa advertencia."""
        row = RawAdSpendRow(
            ad_date=date.today() - timedelta(days=1),
            channel="GOOGLE",
            cost=Decimal("50.00"),
            impressions=100,
            clicks=200,
        )
        assert row.clicks > row.impressions
