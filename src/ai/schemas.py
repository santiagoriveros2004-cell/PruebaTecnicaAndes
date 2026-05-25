"""Schemas Pydantic para entradas y salidas del agente."""
from typing import Any, Literal

from pydantic import BaseModel, Field


class IntentClassification(BaseModel):
    intent: Literal["data_query", "kpi_analysis", "out_of_scope"]
    reasoning: str = Field(description="Breve explicación de por qué se clasificó así")


class AgentResponse(BaseModel):
    answer_text: str = Field(description="Respuesta en lenguaje natural")
    sql_used: str | None = Field(default=None, description="SQL ejecutado, si aplica")
    data: list[dict[str, Any]] = Field(default_factory=list, description="Datos crudos de la consulta")
    recommendations: list[str] = Field(default_factory=list, description="Recomendaciones de negocio")
    confidence: Literal["high", "medium", "low"] = Field(default="medium")
    error: str | None = Field(default=None, description="Mensaje de error, si ocurrió")
