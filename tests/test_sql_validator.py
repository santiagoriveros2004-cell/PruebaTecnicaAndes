"""Tests del validador SQL — verifica que queries maliciosas sean rechazadas."""
import pytest

from src.ai.tools import inject_limit, validate_sql


class TestValidateSql:
    def test_valid_select(self):
        sql = "SELECT channel_code, roi FROM analytics.v_campaign_kpis LIMIT 10"
        valid, reason = validate_sql(sql)
        assert valid is True
        assert reason == ""

    def test_valid_with_cte(self):
        sql = """
        WITH recent AS (
            SELECT * FROM analytics.v_campaign_kpis
            WHERE date_id >= CURRENT_DATE - INTERVAL '7 days'
        )
        SELECT channel_code, AVG(roi) FROM recent GROUP BY channel_code LIMIT 20
        """
        valid, reason = validate_sql(sql)
        assert valid is True

    def test_reject_insert(self):
        sql = "INSERT INTO analytics.dim_channel VALUES (99, 'HACK', 'Hack')"
        valid, reason = validate_sql(sql)
        assert valid is False
        assert "insert" in reason.lower() or "prohibida" in reason.lower()

    def test_reject_update(self):
        sql = "UPDATE analytics.fact_campaign_performance SET total_sales = 0 WHERE fact_id = 1"
        valid, reason = validate_sql(sql)
        assert valid is False

    def test_reject_delete(self):
        sql = "DELETE FROM analytics.stg_sales_raw WHERE id > 0"
        valid, reason = validate_sql(sql)
        assert valid is False

    def test_reject_drop(self):
        sql = "DROP TABLE analytics.fact_campaign_performance"
        valid, reason = validate_sql(sql)
        assert valid is False

    def test_reject_multiple_statements(self):
        sql = "SELECT 1; DROP TABLE analytics.dim_channel"
        valid, reason = validate_sql(sql)
        assert valid is False
        assert "múltiples" in reason.lower() or "multiple" in reason.lower()

    def test_reject_system_tables(self):
        sql = "SELECT * FROM pg_tables LIMIT 10"
        valid, reason = validate_sql(sql)
        assert valid is False
        assert "sistema" in reason.lower()

    def test_reject_empty_sql(self):
        valid, reason = validate_sql("")
        assert valid is False
        assert "vacío" in reason.lower()

    def test_reject_truncate(self):
        sql = "TRUNCATE analytics.stg_sales_raw"
        valid, reason = validate_sql(sql)
        assert valid is False

    def test_reject_create(self):
        sql = "CREATE TABLE analytics.hack AS SELECT * FROM analytics.dim_channel"
        valid, reason = validate_sql(sql)
        assert valid is False


class TestInjectLimit:
    def test_adds_limit_when_missing(self):
        sql = "SELECT * FROM analytics.v_campaign_kpis"
        result = inject_limit(sql)
        assert "LIMIT 1000" in result

    def test_does_not_duplicate_limit(self):
        sql = "SELECT * FROM analytics.v_campaign_kpis LIMIT 50"
        result = inject_limit(sql)
        assert result.lower().count("limit") == 1

    def test_custom_max_rows(self):
        sql = "SELECT * FROM analytics.v_campaign_kpis"
        result = inject_limit(sql, max_rows=500)
        assert "LIMIT 500" in result
