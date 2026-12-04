import logging
from fastapi import FastAPI
from app.modules.conversations.router import router as conv_router
from app.modules.agents.router import router as agents_router
from app.modules.capabilities import queries  # noqa: F401  (registers queries)

logging.basicConfig(level=logging.INFO)
app = FastAPI(title="Agent Platform API")
app.include_router(conv_router)
app.include_router(agents_router)

@app.get("/health")
async def health():
    return {"ok": True}
