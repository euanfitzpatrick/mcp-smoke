"""Load and validate a YAML test suite."""

import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

DEFAULT_TIMEOUT_MS = 30_000
TRANSPORTS = ("streamable-http", "sse")


class SuiteError(Exception):
    """The suite file is missing or invalid."""


@dataclass(frozen=True)
class ServerConfig:
    command: str | None = None
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    cwd: Path | None = None
    url: str | None = None
    transport: str = "streamable-http"
    headers: dict[str, str] = field(default_factory=dict)
    connect_timeout_ms: float = DEFAULT_TIMEOUT_MS


@dataclass(frozen=True)
class Expectation:
    error: bool = False
    required_keys: list[str] = field(default_factory=list)
    values: dict[str, Any] = field(default_factory=dict)
    matches: str | dict[str, str] | None = None
    schema: dict[str, Any] | bool | None = None
    max_latency_ms: float | None = None


@dataclass(frozen=True)
class TestCase:
    name: str
    tool: str
    arguments: dict[str, Any]
    expect: Expectation
    timeout_ms: float


@dataclass(frozen=True)
class Suite:
    server: ServerConfig
    tests: list[TestCase]


class _Loader(yaml.SafeLoader):
    pass


# JSON has no date type, so unquoted dates must stay strings to be sent or compared.
_Loader.yaml_implicit_resolvers = {
    first: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def load_suite(path: Path) -> Suite:
    try:
        raw = yaml.load(path.read_text(encoding="utf-8-sig"), Loader=_Loader)
    except OSError as exc:
        raise SuiteError(f"cannot read {path}: {exc.strerror}") from exc
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise SuiteError(f"cannot parse {path}: {exc}") from exc

    root = _mapping(raw, "suite", {"server", "timeout_ms", "tests"})
    timeout_ms = _positive(root.get("timeout_ms", DEFAULT_TIMEOUT_MS), "timeout_ms")
    tests = _typed(root.get("tests") or [], list, "tests")
    return Suite(
        server=_parse_server(root.get("server"), path.resolve().parent),
        tests=[_parse_test(test, f"tests[{i}]", timeout_ms) for i, test in enumerate(tests)],
    )


def _parse_server(raw: Any, base: Path) -> ServerConfig:
    data = _mapping(raw, "server", set(ServerConfig.__dataclass_fields__))
    if ("command" in data) == ("url" in data):
        raise SuiteError("server: set exactly one of 'command' or 'url'")

    timeout = _positive(data.get("connect_timeout_ms", DEFAULT_TIMEOUT_MS), "server.connect_timeout_ms")
    kind, foreign = (
        ("command", {"transport", "headers"}) if "command" in data else ("url", {"args", "env", "cwd"})
    )
    if misplaced := sorted(foreign & data.keys()):
        raise SuiteError(f"server: {', '.join(misplaced)} cannot be used with '{kind}'")

    if kind == "command":
        args = _typed(data.get("args") or [], list, "server.args")
        cwd = base / _string(data.get("cwd", "."), "server.cwd")
        if not cwd.is_dir():
            raise SuiteError(f"server.cwd: {cwd} is not a directory")
        return ServerConfig(
            command=_string(data["command"], "server.command"),
            args=[_scalar(arg, f"server.args[{i}]") for i, arg in enumerate(args)],
            env=_string_map(data.get("env"), "server.env"),
            cwd=cwd,
            connect_timeout_ms=timeout,
        )

    url = _string(data["url"], "server.url")
    if not url.startswith(("http://", "https://")):
        raise SuiteError("server.url: must start with http:// or https://")
    transport = data.get("transport", "streamable-http")
    if transport not in TRANSPORTS:
        raise SuiteError(f"server.transport: must be one of {', '.join(TRANSPORTS)}")
    return ServerConfig(
        url=url,
        transport=transport,
        headers=_string_map(data.get("headers"), "server.headers"),
        connect_timeout_ms=timeout,
    )


def _parse_test(raw: Any, where: str, default_timeout: float) -> TestCase:
    data = _mapping(raw, where, set(TestCase.__dataclass_fields__))
    tool = _typed(data.get("tool"), str, f"{where}.tool")
    return TestCase(
        name=_typed(data.get("name", tool), str, f"{where}.name"),
        tool=tool,
        arguments=_mapping(data.get("arguments") or {}, f"{where}.arguments"),
        expect=_parse_expect(data.get("expect") or {}, f"{where}.expect"),
        timeout_ms=_positive(data.get("timeout_ms", default_timeout), f"{where}.timeout_ms"),
    )


def _parse_expect(raw: Any, where: str) -> Expectation:
    data = _mapping(raw, where, set(Expectation.__dataclass_fields__))

    required = _typed(data.get("required_keys", []), list, f"{where}.required_keys")
    for i, key in enumerate(required):
        _typed(key, str, f"{where}.required_keys[{i}]")

    matches = data.get("matches")
    if isinstance(matches, dict):
        for key, pattern in _mapping(matches, f"{where}.matches").items():
            _check_regex(pattern, f"{where}.matches.{key}")
    elif "matches" in data:
        _check_regex(matches, f"{where}.matches")

    schema = data.get("schema")
    if "schema" in data:
        _typed(schema, (dict, bool), f"{where}.schema")
        try:
            Draft202012Validator.check_schema(schema)
        except SchemaError as exc:
            raise SuiteError(f"{where}.schema: {exc.message}") from exc

    max_latency = data.get("max_latency_ms")
    if "max_latency_ms" in data:
        _positive(max_latency, f"{where}.max_latency_ms")

    return Expectation(
        error=_typed(data.get("error", False), bool, f"{where}.error"),
        required_keys=required,
        values=_mapping(data.get("values", {}), f"{where}.values"),
        matches=matches,
        schema=schema,
        max_latency_ms=max_latency,
    )


def _typed(value: Any, kind: type | tuple[type, ...], where: str) -> Any:
    if not isinstance(value, kind):
        names = {str: "a string", list: "a list", dict: "a mapping", bool: "true or false"}
        kinds = kind if isinstance(kind, tuple) else (kind,)
        raise SuiteError(f"{where}: must be {' or '.join(names[k] for k in kinds)}")
    return value


def _mapping(value: Any, where: str, allowed: set[str] | None = None) -> dict[str, Any]:
    _typed(value, dict, where)
    for key in value:
        if not isinstance(key, str):
            raise SuiteError(f"{where}: key {key!r} must be a string, quote it")
        if allowed is not None and key not in allowed:
            raise SuiteError(f"{where}: unknown key '{key}' (allowed: {', '.join(sorted(allowed))})")
    return value


def _positive(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < math.inf:
        raise SuiteError(f"{where}: must be a positive number")
    return value


def _check_regex(pattern: Any, where: str) -> None:
    try:
        re.compile(_typed(pattern, str, where))
    except re.error as exc:
        raise SuiteError(f"{where}: invalid regex: {exc}") from exc


def _string(value: Any, where: str) -> str:
    def expand(match: re.Match[str]) -> str:
        name = match[1]
        if name not in os.environ:
            raise SuiteError(f"{where}: environment variable {name} is not set")
        return os.environ[name]

    return re.sub(r"\$\{(\w+)\}", expand, _typed(value, str, where))


def _scalar(value: Any, where: str) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return _string(value, where)


def _string_map(value: Any, where: str) -> dict[str, str]:
    return {key: _scalar(item, f"{where}.{key}") for key, item in _mapping(value or {}, where).items()}
