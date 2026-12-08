"""Shared product serialization helpers used by API and service layers."""

from __future__ import annotations

from typing import Any, Dict, List
import ast
import json


def parse_product_specs(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            try:
                value = ast.literal_eval(value)
            except (ValueError, SyntaxError, RecursionError):
                return {}
        except (ValueError, RecursionError):
            return {}
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        return {}
    return value


def sanitize_specs(specs: Any) -> Dict[str, Any]:
    return {key: value for key, value in parse_product_specs(specs).items() if not key.startswith("__")}


def parse_legacy_images(images: Any) -> List[str]:
    value = images
    if isinstance(value, str):
        try:
            value = ast.literal_eval(value)
        except Exception:
            value = []
    if not isinstance(value, list):
        return []
    return value


def to_web_path(path: str) -> str:
    if path and not path.startswith("/"):
        return f"/{path}"
    return path
