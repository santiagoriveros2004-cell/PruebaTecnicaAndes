# Insight-Extractor & History Tracker

Sistema de análisis de campañas de marketing con gobernanza de datos y agente IA conversacional.

## Quickstart

```bash
# 1. Configurar variables de entorno
cp .env.example .env
# Editar .env con tu GROQ_API_KEY (cuenta gratis en console.groq.com)

# 2. Levantar todo (DB + migraciones + seed + API)
docker compose up --build

# La API queda disponible en http://localhost:8000
# Docs interactivas: http://localhost:8000/docs
```

## Endpoints

| Método | Endpoint | Descripción |
|--------|----------|-------------|
| GET | `/health` | Health check |
| POST | `/chat` | Consulta al agente IA |
| POST | `/data/ingest` | Dispara el pipeline de ingesta |
| GET | `/metrics` | KPIs directos desde la BD |

### Ejemplos de uso

```bash
# Preguntar al agente
curl -X POST http://localhost:8000/chat \
  -H "Content-Type: application/json" \
  -d '{"question": "¿Cuál es el ROI por canal en los últimos 30 días?"}'

# Disparar ingesta
curl -X POST http://localhost:8000/data/ingest

# Ver KPIs directos (contrastar con agente)
curl "http://localhost:8000/metrics?date_from=2026-03-01&date_to=2026-05-23"

# Filtrar por canal
curl "http://localhost:8000/metrics?channel=FACEBOOK"
```

## Stack

- **Python 3.11+** con tipado estricto (type hints, Pydantic v2)
- **FastAPI 0.115** + uvicorn
- **SQLAlchemy 2.0** (sync) + **PostgreSQL 16**
- **Alembic** para migraciones versionadas
- **LangGraph 1.2** para orquestación del agente
- **langchain-groq** + **Llama 3.3 70B** como LLM (Groq, tier gratuito)
- **sqlparse** para validación de SQL generado
- **Docker Compose** para ejecución local reproducible

## Arquitectura del sistema

```
Fuente A (CSV ventas)  ──┐
                          ├──▶ validator.py ──▶ pipeline.py ──▶ PostgreSQL
Fuente B (JSON adspend) ──┘    (Pydantic)       (SCD2, UPSERT)   (analytics.*)
                                                                        │
                                                                        ▼
                                                               v_campaign_kpis
                                                               (ROI, CAC, CTR)
                                                                        │
POST /chat ──▶ classify_intent ──▶ sql_generator (few-shot) ──▶ sql_validator
                                                                        │
                                                          ▼ (válido)   │ (inválido, retry≤2)
                                                   sql_executor         │
                                                   (ai_agent_ro)       │
                                                          │             │
                                                          ▼
                                                      analyzer ──▶ format_response ──▶ JSON
```

## Decisiones de diseño

- **SQLAlchemy sync + run_in_threadpool**: más simple que async SQLAlchemy para un stack con LangGraph (que es síncrono), sin footguns de sesiones async.
- **SCD Tipo 2** en `dim_channel_rate` y `dim_customer`: permite reconstruir el estado histórico del negocio sin sobrescribir el pasado.
- **`ai_agent_ro` role**: el agente NUNCA usa la conexión owner. Separación física de credenciales.
- **Validador estático sqlparse**: capa de seguridad independiente del LLM — incluso si el modelo alucina un DELETE, el validador lo rechaza antes de ejecutarlo.
- **Idempotencia por `source_hash`**: la misma ingesta puede correrse N veces sin duplicar datos.
- **Vista `v_campaign_kpis`**: los KPIs se calculan en tiempo de consulta — siempre frescos, sin riesgo de inconsistencia entre tabla agregada y datos crudos.

## Tests

```bash
# Todos los tests unitarios (sin API key)
python3 -m pytest tests/ -v

# Tests de integración (requiere ANTHROPIC_API_KEY)
python3 -m pytest tests/ -v -m integration
```

## Estructura

```
src/
├── main.py          # FastAPI: /chat, /data/ingest, /metrics
├── config.py        # Settings Pydantic (DATABASE_URL, API keys)
├── db.py            # Engines owner + read-only, SessionLocal
├── data/
│   ├── models.py    # ORM: dim_channel, dim_channel_rate(SCD2), fact, staging
│   ├── validator.py # Pydantic: RawSaleRow, RawAdSpendRow, normalize_channel
│   ├── pipeline.py  # Ingesta idempotente + SCD2 + UPSERT fact
│   └── kpis.py      # get_kpis_snapshot() para /metrics
└── ai/
    ├── agent.py     # Grafo LangGraph: 6 nodos, edges condicionales, anti-bucle
    ├── tools.py     # execute_readonly_sql, validate_sql, inject_limit
    ├── prompts.py   # System prompts + 7 few-shot examples NL→SQL
    └── schemas.py   # AgentResponse, IntentClassification (Pydantic)
```
