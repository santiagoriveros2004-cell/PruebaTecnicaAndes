# Architecture — Como se escalarìa la propuesta?

# Escalabilidad en GCP

La idea principal al mover esto a GCP es no gestionar infraestructura innecesariamente. La API en FastAPI va directo a Cloud Run, que escala automáticamente según el tráfico y baja a cero cuando no hay peticiones,  para un agente de consultas internas no tiene sentido pagar una VM corriendo 24/7. La base de datos pasa a Cloud SQL for PostgreSQL, que ya trae backups automáticos, failover y réplica de lectura sin configuración manual; el rol `ai_agent_ro` que ya existe en el esquema actual se conecta a esa réplica, separando físicamente el tráfico del agente del tráfico de escritura.

Los archivos fuente (CSV, JSON) se depositan en Cloud Storage, que actúa como fuente de verdad para los datos crudos. El pipeline de ingesta se convierte en un Cloud Run Job que se dispara por evento (cuando llega un archivo nuevo al bucket) o por schedule vía Cloud Scheduler. Esto reemplaza el script local `seed_db.py` con algo reproducible y auditable.

Para la capa analítica, cuando el volumen de datos crezca más allá de lo que PostgreSQL maneja cómodamente, la evolución natural es introducir BigQuery como warehouse. Ahí es donde entra dbt: en lugar de mantener vistas SQL manuales como `v_campaign_kpis`, los modelos dbt versionan esas transformaciones en el repositorio, generan documentación automática y permiten correr tests de calidad (unicidad, nulos, rangos válidos) antes de que los datos lleguen al warehouse. Es básicamente llevar a producción lo que hoy hacen los validadores Pydantic, pero a escala de warehouse.

El agente LLM en producción usaría Vertex AI o la API de Anthropic/Groq según el modelo que se elija, con la API key almacenada en Secret Manager. Nada de variables de entorno hardcodeadas — cualquier credencial rota se reemplaza en Secret Manager sin tocar el código ni redesplegar.

# CI/CD en Azure DevOps

El pipeline trabaja con tres ambientes: feature branches para desarrollo, staging para validación, y main para producción. Los merges a staging son automáticos cuando pasan los tests; los merges a main requieren PR con aprobación manual.

El orden de las etapas importa. Primero corren los tests unitarios, los 41 que ya existen no necesitan base de datos ni API key, así que son rápidos y baratos de correr en cada push. Si pasan, se construye la imagen Docker y se sube al registro. Ahí viene la parte crítica: antes de desplegar la nueva versión de la API, corre `alembic upgrade head` como un Cloud Run Job separado. Esto garantiza que la base de datos siempre está migrada antes de que el código nuevo empiece a recibir tráfico,  evita el caso donde la API nueva asume una columna que todavía no existe.

Para staging el despliegue es automático. Para producción hay una aprobación manual intermedia, que sirve como último checkpoint antes de afectar usuarios reales.

El rollback de una migración se hace con `alembic downgrade -1` como job manual en el pipeline, disponible pero que requiere acción explícita. Todas las migraciones del proyecto ya tienen implementado el método `downgrade()`. Para migraciones destructivas como DROP COLUMN, la estrategia es hacerlo en dos releases: primero se deja de usar la columna en el código, y en el siguiente release se elimina del esquema — así cualquier rollback del segundo release no rompe el primero. Como última línea de defensa, Cloud SQL tiene Point-in-Time Recovery habilitado.

Los prompts del agente (few-shot examples, system prompts) viven en `src/ai/prompts.py` y se versionan con el código. Cualquier cambio que afecte el comportamiento del agente tiene que pasar por un test de regresión de integración antes de llegar a producción.
