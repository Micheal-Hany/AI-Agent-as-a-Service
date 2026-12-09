from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    DATABASE_URL: str
    DATA_DATABASE_URL: str = ""
    AI_BASE_URL: str = "https://api.groq.com/openai/v1"
    AI_MODEL: str = "openai/gpt-oss-20b"
    AI_API_KEY: str = ""
    AI_MAX_TOOL_ROUNDS: int = 5
    AI_MAX_SECONDS: int = 45
    DEFAULT_TENANT_SLUG: str = "church"   # which tenant the dashboard login form signs into
    COOKIE_SECURE: bool = False            # set true when served over HTTPS
    SESSION_HOURS: int = 12
    AI_MAX_RETRIES: int = 4          # provider 429/5xx retries (SDK honours Retry-After)
    AI_REASONING_EFFORT: str = ""   # "" = provider default; low|medium|high for reasoning models (gpt-oss)

settings = Settings()
