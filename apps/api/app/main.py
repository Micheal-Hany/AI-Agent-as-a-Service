import logging, pathlib
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from app.core.config import settings
from app.modules.agents.router import router as agents_router
from app.modules.auth.router import router as auth_router
from app.modules.conversations.router import router as conv_router
from app.modules.users.router import router as users_router
from app.modules.capabilities import queries  # noqa: F401  (registers queries)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("startup")

class UTF8JSONResponse(JSONResponse):
    # explicit charset so clients (e.g. Windows PowerShell 5) don't decode Arabic as Latin-1
    media_type = "application/json; charset=utf-8"

app = FastAPI(title="Agent Platform API", default_response_class=UTF8JSONResponse)
for r in (auth_router, users_router, agents_router, conv_router):
    app.include_router(r)

_UI_CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
           "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")

@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    if request.url.path.startswith("/app"):
        resp.headers["Content-Security-Policy"] = _UI_CSP        # strict: no inline scripts, no third parties
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Cache-Control"] = "no-store"
    return resp

app.mount("/app", StaticFiles(directory=pathlib.Path(__file__).parent / "static", html=True), name="ui")

@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse("/app/")

@app.on_event("startup")
async def _warn_llm_config():
    local = "ollama" in settings.AI_BASE_URL or "localhost" in settings.AI_BASE_URL
    if settings.AI_API_KEY in ("", "none", "put-your-groq-key-here") and not local:
        log.warning("AI_API_KEY is not set: LLM calls to %s will fail", settings.AI_BASE_URL)
    log.info("LLM: %s @ %s", settings.AI_MODEL, settings.AI_BASE_URL)

@app.get("/health")
async def health():
    return {"ok": True}
