import logging
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from app.core.config import settings
from app.modules.conversations.router import router as conv_router
from app.modules.agents.router import router as agents_router
from app.modules.capabilities import queries  # noqa: F401  (registers queries)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("startup")

class UTF8JSONResponse(JSONResponse):
    # explicit charset so clients (e.g. Windows PowerShell 5) don't decode Arabic as Latin-1
    media_type = "application/json; charset=utf-8"

app = FastAPI(title="Agent Platform API", default_response_class=UTF8JSONResponse)
app.include_router(conv_router)
app.include_router(agents_router)

@app.on_event("startup")
async def _warn_llm_config():
    local = "ollama" in settings.AI_BASE_URL or "localhost" in settings.AI_BASE_URL
    if settings.AI_API_KEY in ("", "none", "put-your-groq-key-here") and not local:
        log.warning("AI_API_KEY is not set: LLM calls to %s will fail", settings.AI_BASE_URL)
    log.info("LLM: %s @ %s", settings.AI_MODEL, settings.AI_BASE_URL)

@app.get("/health")
async def health():
    return {"ok": True}
