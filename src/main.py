"""FastAPI — endpoints /chat, /data/ingest, /metrics y /health."""
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.ai.agent import run_agent
from src.ai.schemas import AgentResponse
from src.data.kpis import get_kpis_snapshot
from src.data.pipeline import run_full_pipeline
from src.db import get_db, get_db_ro

# Carpeta de datos dentro del contenedor / local
DATA_DIR = Path(__file__).parent.parent / "data"

app = FastAPI(
    title="Insight-Extractor & History Tracker",
    description="API de análisis de campañas de marketing con agente IA y gobernanza de datos",
    version="0.1.0",
)


# Request / Response models

class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class ChatResponse(BaseModel):
    answer_text: str
    sql_used: str | None = None
    data: list[dict[str, Any]] = []
    recommendations: list[str] = []
    confidence: str = "medium"
    error: str | None = None


class IngestResponse(BaseModel):
    status: str
    sales: dict[str, Any]
    adspend: dict[str, Any]
    total_rows_processed: int
    total_rows_inserted: int
    total_rows_rejected: int


class MetricsResponse(BaseModel):
    date_from: date | None = None
    date_to: date | None = None
    channel_code: str | None = None
    metrics: list[dict[str, Any]]


# Endpoints

@app.get("/health", tags=["Ops"])
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/chat", response_model=ChatResponse, tags=["AI Agent"])
async def chat(
    request: ChatRequest,
    db_ro: Session = Depends(get_db_ro),
) -> ChatResponse:
    """Interactúa con el agente de IA de forma asíncrona.

    El agente clasifica la intención, genera SQL seguro, lo ejecuta y produce
    un diagnóstico de negocio con recomendaciones.
    """
    try:
        agent_result: AgentResponse = await run_in_threadpool(
            run_agent, request.question, db_ro
        )
        return ChatResponse(
            answer_text=agent_result.answer_text,
            sql_used=agent_result.sql_used,
            data=agent_result.data,
            recommendations=agent_result.recommendations,
            confidence=agent_result.confidence,
            error=agent_result.error,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/data/ingest", response_model=IngestResponse, tags=["Data Pipeline"])
async def ingest_data(
    db: Session = Depends(get_db),
) -> IngestResponse:
    """Dispara el pipeline completo de ingesta y gobernanza de datos.

    Lee los archivos seed (sales_seed.csv y adspend_seed.json), valida,
    normaliza canales, deduplica y carga en la base de datos analítica.
    """
    sales_csv = DATA_DIR / "sales_seed.csv"
    adspend_json = DATA_DIR / "adspend_seed.json"

    if not sales_csv.exists() or not adspend_json.exists():
        raise HTTPException(
            status_code=404,
            detail="Archivos de seed no encontrados. Ejecuta primero: python scripts/seed_data.py",
        )

    try:
        report = await run_in_threadpool(run_full_pipeline, db, sales_csv, adspend_json)
        return IngestResponse(
            status="ok",
            **report,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.get("/metrics", response_model=MetricsResponse, tags=["Metrics"])
async def get_metrics(
    date_from: date | None = None,
    date_to: date | None = None,
    channel: str | None = None,
    db: Session = Depends(get_db),
) -> MetricsResponse:
    """Devuelve KPIs actuales directamente desde la vista v_campaign_kpis.

    Útil para contrastar con las respuestas del agente IA.
    Parámetros opcionales de filtrado: date_from, date_to, channel (ej. FACEBOOK).
    """
    try:
        kpis = await run_in_threadpool(
            get_kpis_snapshot, db, date_from, date_to, channel
        )
        return MetricsResponse(
            date_from=date_from,
            date_to=date_to,
            channel_code=channel,
            metrics=kpis,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e
