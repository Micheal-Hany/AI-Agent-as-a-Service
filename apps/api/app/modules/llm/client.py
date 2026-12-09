"""Thin OpenAI-compatible gateway (Groq now; any compatible provider later via env)."""
from openai import AsyncOpenAI
from app.core.config import settings

_client = AsyncOpenAI(base_url=settings.AI_BASE_URL, api_key=settings.AI_API_KEY or "missing",
                      max_retries=settings.AI_MAX_RETRIES)

def resolve_model(agent_model: str) -> str:
    return settings.AI_MODEL if agent_model in ("", "default") else agent_model

async def complete(messages: list[dict], tools: list[dict] | None, model: str):
    kwargs = dict(model=model, messages=messages, temperature=0.2)
    if tools:
        kwargs["tools"] = tools
        kwargs["tool_choice"] = "auto"
    if settings.AI_REASONING_EFFORT:
        kwargs["extra_body"] = {"reasoning_effort": settings.AI_REASONING_EFFORT}
    return await _client.chat.completions.create(**kwargs)
