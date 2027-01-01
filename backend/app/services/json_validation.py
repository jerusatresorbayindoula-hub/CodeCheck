import json
from typing import Any, TypeVar

from pydantic import BaseModel


T = TypeVar("T", bound=BaseModel)


def parse_json_list(raw: str | None, *, item_model: type[T] | None = None) -> list[Any]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(parsed, list):
        return []
    if item_model is None:
        return parsed
    validated: list[T] = []
    for item in parsed:
        try:
            validated.append(item_model.model_validate(item))
        except Exception:
            continue
    return validated


def parse_json_dict(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}
