"""Writes src/api/types.ts from the server's own description of its API.

    uv run python web/api_types.py

A test in server/tests fails when the file is out of date.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from thesis_server.app import create_app
from thesis_server.settings import Settings

FILE = Path(__file__).parent / "src" / "api" / "types.ts"
_RENAMED = {"Record": "WorkRecord", "Document": "ReadDocument"}  # these names already mean something in TypeScript
_SIMPLE = {"string": "string", "integer": "number", "number": "number", "boolean": "boolean", "null": "null"}


def types() -> str:
    app = create_app(Settings(database_url="postgresql://nowhere/none"))  # type: ignore[arg-type]
    shapes: dict[str, dict[str, Any]] = app.openapi()["components"]["schemas"]
    parts = ["// Written by web/api_types.py. Don't edit.\n"]
    for original, shape in sorted(shapes.items()):
        if original in ("HTTPValidationError", "ValidationError"):
            continue
        name = _RENAMED.get(original, original)
        if "enum" in shape:
            parts.append(f"export type {name} = {_type(shape)};\n")
            continue
        parts.append(f"export interface {name} {{")
        # The server always sends every field, also when it has a default.
        parts += [f"  {field}: {_type(about)};" for field, about in shape["properties"].items()]
        parts.append("}\n")
    return "\n".join(parts)


def _type(about: dict[str, Any]) -> str:
    if "$ref" in about:
        name = str(about["$ref"]).rsplit("/", 1)[-1]
        return _RENAMED.get(name, name)
    if "enum" in about:
        return " | ".join(f'"{value}"' for value in about["enum"])
    if "anyOf" in about:
        return " | ".join(_type(option) for option in about["anyOf"])
    if about["type"] == "array":
        inner = _type(about["items"])
        return f"({inner})[]" if " | " in inner else f"{inner}[]"
    if about["type"] == "object":
        key = _type(about["propertyNames"]) if "propertyNames" in about else "string"
        return f"Record<{key}, {_type(about['additionalProperties'])}>"
    return _SIMPLE[about["type"]]


if __name__ == "__main__":
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(types(), "utf-8")
    print(f"Wrote {FILE}")
