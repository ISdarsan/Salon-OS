"""JSON-schema helpers: providers want a flat, self-contained schema, and text checks need the numbers in a string."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel

_DROP_ALWAYS = {"title", "$defs", "definitions", "default", "examples", "description"}
# Keywords the Gemini response schema does not accept (it supports an OpenAPI subset).
_GEMINI_DROP = {
    "additionalProperties",
    "maxLength",
    "minLength",
    "pattern",
    "maximum",
    "minimum",
    "exclusiveMinimum",
    "exclusiveMaximum",
}


def inline_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The model's JSON schema with every $ref resolved in place and presentation keywords removed."""
    raw = model.model_json_schema()
    defs: dict[str, Any] = raw.get("$defs", {})

    def walk(node: Any, depth: int = 0) -> Any:
        if depth > 12:
            raise ValueError("schema nests too deeply")
        if isinstance(node, dict):
            if "$ref" in node:
                name = str(node["$ref"]).rsplit("/", 1)[-1]
                return walk(defs[name], depth + 1)
            return {k: walk(v, depth + 1) for k, v in node.items() if k not in _DROP_ALWAYS}
        if isinstance(node, list):
            return [walk(v, depth + 1) for v in node]
        return node

    out = walk(raw)
    if not isinstance(out, dict):
        raise ValueError("a model schema is always an object")
    return out


def to_gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Gemini's responseSchema: same shape, minus keywords it rejects; `anyOf [x, null]` becomes nullable x."""

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            any_of = node.get("anyOf")
            if isinstance(any_of, list):
                non_null = [n for n in any_of if n.get("type") != "null"]
                if len(non_null) == 1 and len(any_of) == 2:
                    return {**walk(non_null[0]), "nullable": True}
            return {k: walk(v) for k, v in node.items() if k not in _GEMINI_DROP}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    out = walk(schema)
    if not isinstance(out, dict):
        raise ValueError("a model schema is always an object")
    return out


_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


def normalise_number(text: str) -> str:
    """'8.000' -> '8', '12,5' -> '12.5': numbers are compared by value, not by formatting."""
    value = text.replace(",", ".")
    if "." in value:
        value = value.rstrip("0").rstrip(".")
    return value or "0"


def numbers_in(text: str) -> set[str]:
    return {normalise_number(m) for m in _NUMBER.findall(text)}
