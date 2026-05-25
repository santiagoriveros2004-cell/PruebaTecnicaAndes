from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://insight_owner:ownerpass@localhost:5432/insightdb"
    database_url_ro: str = "postgresql://ai_agent_ro:ropass@localhost:5432/insightdb"

    groq_api_key: str = ""
    llm_model: str = "llama-3.3-70b-versatile"

    env: str = "development"
    log_level: str = "INFO"


settings = Settings()
