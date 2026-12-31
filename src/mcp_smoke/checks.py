"""Evaluate assertions against a tool result."""

import json
import re
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import best_match
from mcp.types import CallToolResult, TextContent
from referencing import Registry
from referencing.exceptions import Unresolvable

from mcp_smoke.suite import Expectation

_MISSING = object()


def result_text(result: CallToolResult) -> str:
    return "\n".join(block.text for block in result.content if isinstance(block, TextContent))


def result_payload(result: CallToolResult) -> Any:
    """Structured content if present, otherwise the text parsed as JSON, otherwise the raw text."""
    if result.structured_content is not None:
        return result.structured_content
    text = result_text(result)
    try:
        return json.loads(text)
    except ValueError:
        return text


def check_result(expect: Expectation, result: CallToolResult, elapsed_ms: float) -> list[str]:
    text = result_text(result)
    if result.is_error and not expect.error:
        return [f"tool returned an error: {text or '(no message)'}"]

    payload = result_payload(result)
    failures = []
    if expect.error and not result.is_error:
        failures.append("expected the tool to return an error, but it succeeded")

    for path in expect.required_keys:
        if _lookup(payload, path) is _MISSING:
            failures.append(f"missing key '{path}'")

    for path, expected in expect.values.items():
        actual = _lookup(payload, path)
        if actual is _MISSING:
            failures.append(f"missing key '{path}'")
        elif not _json_equal(expected, actual):
            failures.append(f"'{path}': expected {_show(expected)}, got {_show(actual)}")

    failures += _check_matches(expect.matches, payload, text)
    if expect.schema is not None:
        failures += _check_schema(expect.schema, payload)

    if expect.max_latency_ms is not None and elapsed_ms > expect.max_latency_ms:
        failures.append(f"took {elapsed_ms:.1f} ms, limit is {expect.max_latency_ms:g} ms")
    return failures


def _check_matches(matches: str | dict[str, str] | None, payload: Any, text: str) -> list[str]:
    if matches is None:
        return []
    if isinstance(matches, str):
        return [] if re.search(matches, text) else [f"text {_show(text)} does not match /{matches}/"]
    failures = []
    for path, pattern in matches.items():
        actual = _lookup(payload, path)
        if actual is _MISSING:
            failures.append(f"missing key '{path}'")
            continue
        subject = actual if isinstance(actual, str) else json.dumps(actual, ensure_ascii=False)
        if not re.search(pattern, subject):
            failures.append(f"'{path}': {_show(actual)} does not match /{pattern}/")
    return failures


def _check_schema(schema: dict[str, Any] | bool, payload: Any) -> list[str]:
    # An empty registry stops jsonschema fetching remote $ref targets over the network.
    validator = Draft202012Validator(schema, registry=Registry())
    try:
        error = best_match(validator.iter_errors(payload))
    except Unresolvable as exc:
        return [f"schema: cannot resolve $ref: {exc}"]
    return [f"schema: {error.json_path}: {error.message}"] if error else []


def _lookup(payload: Any, path: str) -> Any:
    """Resolve a dotted path. A key that itself contains dots matches if spelt in full."""
    if isinstance(payload, dict) and path in payload:
        return payload[path]
    current = payload
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and re.fullmatch(r"[0-9]+", part) and int(part) < len(current):
            current = current[int(part)]
        else:
            return _MISSING
    return current


def _json_equal(expected: Any, actual: Any) -> bool:
    # Python treats True == 1; JSON Schema "const" does not.
    return Draft202012Validator({"const": expected}).is_valid(actual)


def _show(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)
