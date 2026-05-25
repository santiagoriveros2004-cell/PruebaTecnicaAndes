"""Role ai_agent_ro con permisos de solo lectura sobre analytics

Revision ID: 003
Revises: 002
Create Date: 2026-05-23
"""
from typing import Sequence, Union

from alembic import op

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Crear role si no existe (idempotente)
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'ai_agent_ro') THEN
                CREATE ROLE ai_agent_ro WITH LOGIN PASSWORD 'ropass';
            END IF;
        END
        $$;
    """)

    op.execute("GRANT CONNECT ON DATABASE insightdb TO ai_agent_ro;")
    op.execute("GRANT USAGE ON SCHEMA analytics TO ai_agent_ro;")
    op.execute("GRANT SELECT ON ALL TABLES IN SCHEMA analytics TO ai_agent_ro;")
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA analytics "
        "GRANT SELECT ON TABLES TO ai_agent_ro;"
    )


def downgrade() -> None:
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA analytics "
        "REVOKE SELECT ON TABLES FROM ai_agent_ro;"
    )
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA analytics FROM ai_agent_ro;")
    op.execute("REVOKE USAGE ON SCHEMA analytics FROM ai_agent_ro;")
    op.execute("REVOKE CONNECT ON DATABASE insightdb FROM ai_agent_ro;")
    op.execute("DROP ROLE IF EXISTS ai_agent_ro;")
