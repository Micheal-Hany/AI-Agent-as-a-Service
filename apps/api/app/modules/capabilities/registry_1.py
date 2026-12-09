from dataclasses import dataclass
from typing import Callable
from pydantic import BaseModel

@dataclass
class Capability:
    name: str
    kind: str                      # "query" | "tool"
    description: str
    input_model: type[BaseModel]
    output_model: type[BaseModel]  # also acts as the column allow-list
    handler: Callable
    is_write: bool = False
    returns_untrusted: bool = True
    sends_external: bool = False
    version: int = 1

REGISTRY: dict[str, Capability] = {}

def capability(name, description, input_model, output_model, kind="query", **kw):
    def deco(fn):
        REGISTRY[name] = Capability(name, kind, description, input_model, output_model, fn, **kw)
        return fn
    return deco

def tool_schemas(names: list[str]) -> list[dict]:
    return [{
        "type": "function",
        "function": {
            "name": c.name,
            "description": c.description,
            "parameters": c.input_model.model_json_schema(),
        },
    } for n in names if (c := REGISTRY.get(n))]
