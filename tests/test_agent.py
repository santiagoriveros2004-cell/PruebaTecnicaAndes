"""Tests del grafo LangGraph — unit tests con LLM mockeado."""
from unittest.mock import MagicMock, patch

import pytest

from src.ai.agent import (
    AgentState,
    classify_intent_node,
    format_response_node,
    route_intent,
    route_validation,
    sql_generator_node,
    sql_validator_node,
)
from src.ai.schemas import AgentResponse
from langchain_core.messages import HumanMessage


def _base_state(**overrides) -> AgentState:
    state = AgentState(
        messages=[HumanMessage(content="¿Cuál es el ROI por canal?")],
        intent="",
        sql_query=None,
        sql_attempts=0,
        query_results=None,
        final_response=None,
        error=None,
        db_session=MagicMock(),
    )
    state.update(overrides)
    return state


class TestRouting:
    def test_data_query_routes_to_sql(self):
        state = _base_state(intent="data_query")
        assert route_intent(state) == "sql_generator"

    def test_kpi_analysis_routes_to_sql(self):
        state = _base_state(intent="kpi_analysis")
        assert route_intent(state) == "sql_generator"

    def test_out_of_scope_routes_to_format(self):
        state = _base_state(intent="out_of_scope")
        assert route_intent(state) == "format_response"

    def test_valid_sql_routes_to_executor(self):
        state = _base_state(error=None, sql_attempts=1)
        assert route_validation(state) == "sql_executor"

    def test_invalid_sql_with_attempts_retries(self):
        state = _base_state(error="SQL prohibido", sql_attempts=1)
        assert route_validation(state) == "sql_generator"

    def test_invalid_sql_max_attempts_fails(self):
        state = _base_state(error="SQL prohibido", sql_attempts=2)
        assert route_validation(state) == "format_response"


class TestFormatResponseNode:
    def test_out_of_scope_response(self):
        state = _base_state(intent="out_of_scope", final_response=None)
        result = format_response_node(state)
        resp = result["final_response"]
        assert "marketing" in resp["answer_text"].lower() or "ventas" in resp["answer_text"].lower()
        assert resp["error"] is None

    def test_error_response(self):
        state = _base_state(
            intent="data_query",
            final_response=None,
            error="Error de conexión",
        )
        result = format_response_node(state)
        resp = result["final_response"]
        assert resp["error"] == "Error de conexión"
        assert resp["confidence"] == "low"

    def test_valid_response_passthrough(self):
        existing = {
            "answer_text": "El ROI de Facebook es 1.5",
            "sql_used": "SELECT roi FROM analytics.v_campaign_kpis LIMIT 10",
            "data": [{"channel_code": "FACEBOOK", "roi": 1.5}],
            "recommendations": ["Aumentar inversión en Facebook"],
            "confidence": "high",
            "error": None,
        }
        state = _base_state(final_response=existing)
        result = format_response_node(state)
        resp = result["final_response"]
        assert resp["answer_text"] == existing["answer_text"]
        assert resp["confidence"] == "high"


class TestSqlValidatorNode:
    def test_valid_sql_passes(self):
        state = _base_state(
            sql_query="SELECT * FROM analytics.v_campaign_kpis LIMIT 10",
            sql_attempts=1,
        )
        result = sql_validator_node(state)
        assert result.get("error") is None

    def test_invalid_sql_sets_error(self):
        state = _base_state(
            sql_query="DROP TABLE analytics.fact_campaign_performance",
            sql_attempts=1,
        )
        result = sql_validator_node(state)
        assert result.get("error") is not None


class TestClassifyIntentNode:
    @patch("src.ai.agent._get_llm")
    def test_classify_data_query(self, mock_get_llm):
        mock_llm = MagicMock()
        mock_llm.invoke.return_value = MagicMock(
            content='{"intent": "data_query", "reasoning": "Pregunta sobre datos"}'
        )
        mock_get_llm.return_value = mock_llm

        state = _base_state(messages=[HumanMessage(content="¿Cuál es el ROI de Facebook?")])
        result = classify_intent_node(state)
        assert result["intent"] == "data_query"
        assert result["sql_attempts"] == 0

    @patch("src.ai.agent._get_llm")
    def test_classify_out_of_scope(self, mock_get_llm):
        mock_llm = MagicMock()
        mock_llm.invoke.return_value = MagicMock(
            content='{"intent": "out_of_scope", "reasoning": "No es marketing"}'
        )
        mock_get_llm.return_value = mock_llm

        state = _base_state(messages=[HumanMessage(content="¿Qué tiempo hace hoy?")])
        result = classify_intent_node(state)
        assert result["intent"] == "out_of_scope"


class TestSqlGeneratorNode:
    @patch("src.ai.agent._get_llm")
    def test_generates_sql(self, mock_get_llm):
        mock_llm = MagicMock()
        mock_llm.invoke.return_value = MagicMock(
            content='{"sql": "SELECT channel_code, roi FROM analytics.v_campaign_kpis LIMIT 10"}'
        )
        mock_get_llm.return_value = mock_llm

        state = _base_state(
            intent="data_query",
            sql_attempts=0,
            messages=[HumanMessage(content="¿ROI por canal?")],
        )
        result = sql_generator_node(state)
        assert "SELECT" in result["sql_query"].upper()
        assert result["sql_attempts"] == 1
