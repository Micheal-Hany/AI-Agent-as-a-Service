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

settings = Settings()
