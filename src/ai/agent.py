"""Agente conversacional con LangGraph 
"""
import json
import re
from typing import Annotated, Any, Literal

from langchain_groq import ChatGroq
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages
from sqlalchemy.orm import Session
from typing_extensions import TypedDict

from src.ai.prompts import (
    ANALYZER_PROMPT,
    INTENT_CLASSIFICATION_PROMPT,
    SQL_GENERATOR_PROMPT,
)
from src.ai.schemas import AgentResponse, IntentClassification
from src.ai.tools import execute_readonly_sql, validate_sql, inject_limit
from src.config import settings

MAX_SQL_ATTEMPTS = 2


# Estado del agente

class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    intent: str                         
    sql_query: str | None
    sql_attempts: int                    # contador anti-bucle
    query_results: list[dict[str, Any]] | None
    final_response: dict[str, Any] | None
    error: str | None
    db_session: Any                    


# Cliente LLM

def _get_llm(temperature: float = 0.0) -> ChatGroq:
    return ChatGroq(
        model=settings.llm_model,
        api_key=settings.groq_api_key,
        temperature=temperature,
        max_tokens=2048,
    )


# Nodos del grafo

def classify_intent_node(state: AgentState) -> dict:
    """Determina la intención del usuario: data_query, kpi_analysis o out_of_scope."""
    last_human = next(
        (m.content for m in reversed(state["messages"]) if isinstance(m, HumanMessage)),
        "",
    )

    llm = _get_llm()
    response = llm.invoke([
        SystemMessage(content=INTENT_CLASSIFICATION_PROMPT),
        HumanMessage(content=f"Clasifica esta pregunta: {last_human}"),
    ])

    try:
        raw = response.content
        json_match = re.search(r"\{.*\}", raw, re.DOTALL)
        if json_match:
            data = json.loads(json_match.group())
            classification = IntentClassification(**data)
        else:
            classification = IntentClassification(
                intent="data_query",
                reasoning="No se pudo parsear clasificación, asumiendo data_query",
            )
    except Exception:
        classification = IntentClassification(
            intent="data_query",
            reasoning="Error en clasificación, asumiendo data_query",
        )

    return {"intent": classification.intent, "sql_attempts": 0}


def sql_generator_node(state: AgentState) -> dict:
    """Traduce la pregunta del usuario a SQL usando few-shot prompting."""
    last_human = next(
        (m.content for m in reversed(state["messages"]) if isinstance(m, HumanMessage)),
        "",
    )
    attempts = state.get("sql_attempts", 0) + 1

    # En reintentos, añadir contexto del error anterior
    retry_context = ""
    if attempts > 1 and state.get("error"):
        retry_context = f"\n\nINTENTO ANTERIOR FALLÓ: {state['error']}\nCorrige el SQL."

    llm = _get_llm()
    response = llm.invoke([
        SystemMessage(content=SQL_GENERATOR_PROMPT),
        HumanMessage(content=f"Pregunta: {last_human}{retry_context}\n\nResponde SOLO con JSON: {{\"sql\": \"...\"}}")
    ])

    try:
        raw = response.content
        json_match = re.search(r"\{.*\}", raw, re.DOTALL)
        if json_match:
            data = json.loads(json_match.group())
            sql = data.get("sql", "").strip()
        else:
            sql = raw.strip()
    except Exception:
        sql = response.content.strip()

    return {"sql_query": sql, "sql_attempts": attempts, "error": None}


def sql_validator_node(state: AgentState) -> dict:
    """Valida que el SQL generado sea seguro (solo SELECT, sin keywords peligrosas)."""
    sql = state.get("sql_query", "")

    is_valid, reason = validate_sql(sql)
    if not is_valid:
        return {"error": reason}

    safe_sql = inject_limit(sql)
    return {"sql_query": safe_sql, "error": None}


def sql_executor_node(state: AgentState) -> dict:
    """Ejecuta el SQL validado contra la conexión read-only."""
    sql = state.get("sql_query", "")
    session: Session = state["db_session"]

    rows, error = execute_readonly_sql(session, sql)
    if error:
        return {"error": error, "query_results": []}

    return {"query_results": rows, "error": None}


def analyzer_node(state: AgentState) -> dict:
    """Analiza los resultados y genera diagnóstico de negocio."""
    last_human = next(
        (m.content for m in reversed(state["messages"]) if isinstance(m, HumanMessage)),
        "",
    )
    results = state.get("query_results", [])
    sql_used = state.get("sql_query", "")

    results_preview = json.dumps(results[:20], default=str, ensure_ascii=False, indent=2)

    llm = _get_llm(temperature=0.3)
    response = llm.invoke([
        SystemMessage(content=ANALYZER_PROMPT),
        HumanMessage(content=(
            f"Pregunta del usuario: {last_human}\n\n"
            f"SQL ejecutado:\n```sql\n{sql_used}\n```\n\n"
            f"Datos obtenidos ({len(results)} filas):\n{results_preview}\n\n"
            f"Genera el análisis y las recomendaciones."
        )),
    ])

    analysis_text = response.content

    # Extraer recomendaciones del texto de forma simple
    recommendations = []
    for line in analysis_text.split("\n"):
        line = line.strip()
        if line.startswith(("-", "•", "*", "→")) or (len(line) > 10 and line[0].isdigit() and line[1] in ".):"):
            clean = re.sub(r"^[-•*→\d.):]+\s*", "", line).strip()
            if clean:
                recommendations.append(clean)

    # Guardar respuesta parcial en el estado para format_response
    return {
        "final_response": {
            "answer_text": analysis_text,
            "sql_used": sql_used,
            "data": results[:100],
            "recommendations": recommendations[:5],
            "confidence": "high" if len(results) > 0 else "low",
            "error": None,
        }
    }


def format_response_node(state: AgentState) -> dict:
    """Empaca la respuesta final en el schema AgentResponse."""
    existing = state.get("final_response")

    if existing:
        # Normalizar confidence a literal válido
        confidence_raw = existing.get("confidence", "medium")
        if confidence_raw not in ("high", "medium", "low"):
            confidence_raw = "medium"

        response = AgentResponse(
            answer_text=existing.get("answer_text", ""),
            sql_used=existing.get("sql_used"),
            data=existing.get("data", []),
            recommendations=existing.get("recommendations", []),
            confidence=confidence_raw,
            error=existing.get("error"),
        )
    elif state.get("intent") == "out_of_scope":
        response = AgentResponse(
            answer_text=(
                "Lo siento, solo puedo responder preguntas sobre métricas de marketing y ventas. "
                "Puedes preguntarme sobre ROI por canal, CAC, tasas de conversión, "
                "comparativas entre canales o tendencias históricas."
            ),
            confidence="high",
        )
    else:
        error_msg = state.get("error", "Error desconocido")
        response = AgentResponse(
            answer_text=f"No pude procesar tu consulta. {error_msg}",
            error=error_msg,
            confidence="low",
        )

    return {"final_response": response.model_dump()}


# Funciones de routing (condicionales)

def route_intent(state: AgentState) -> Literal["sql_generator", "format_response"]:
    if state.get("intent") in ("data_query", "kpi_analysis"):
        return "sql_generator"
    return "format_response"


def route_validation(
    state: AgentState,
) -> Literal["sql_executor", "sql_generator", "format_response"]:
    error = state.get("error")
    attempts = state.get("sql_attempts", 0)

    if not error:
        return "sql_executor"
    if attempts < MAX_SQL_ATTEMPTS:
        return "sql_generator"
    return "format_response"


# Construcción del grafo

def _build_graph() -> StateGraph:
    graph = StateGraph(AgentState)

    graph.add_node("classify_intent", classify_intent_node)
    graph.add_node("sql_generator", sql_generator_node)
    graph.add_node("sql_validator", sql_validator_node)
    graph.add_node("sql_executor", sql_executor_node)
    graph.add_node("analyzer", analyzer_node)
    graph.add_node("format_response", format_response_node)

    graph.set_entry_point("classify_intent")
    graph.add_conditional_edges(
        "classify_intent",
        route_intent,
        {"sql_generator": "sql_generator", "format_response": "format_response"},
    )
    graph.add_edge("sql_generator", "sql_validator")
    graph.add_conditional_edges(
        "sql_validator",
        route_validation,
        {
            "sql_executor": "sql_executor",
            "sql_generator": "sql_generator",
            "format_response": "format_response",
        },
    )
    graph.add_edge("sql_executor", "analyzer")
    graph.add_edge("analyzer", "format_response")
    graph.add_edge("format_response", END)

    return graph


agent_graph = _build_graph().compile()


# API pública

def run_agent(question: str, db_session: Session) -> AgentResponse:
    """Ejecuta el agente con una pregunta y devuelve la respuesta estructurada."""
    initial_state: AgentState = {
        "messages": [HumanMessage(content=question)],
        "intent": "",
        "sql_query": None,
        "sql_attempts": 0,
        "query_results": None,
        "final_response": None,
        "error": None,
        "db_session": db_session,
    }

    result = agent_graph.invoke(initial_state)
    raw = result.get("final_response", {})

    return AgentResponse(
        answer_text=raw.get("answer_text", "Sin respuesta"),
        sql_used=raw.get("sql_used"),
        data=raw.get("data", []),
        recommendations=raw.get("recommendations", []),
        confidence=raw.get("confidence", "low"),
        error=raw.get("error"),
    )
