"""Connect to a server and run a suite against it."""

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx2
from mcp import Client, MCPError, StdioServerParameters
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import ConnectionClosedError, RequestTimeoutError
from mcp.types import CallToolResult, TextContent, Tool

from mcp_smoke.checks import check_result
from mcp_smoke.suite import ServerConfig, Suite, TestCase


class ServerError(Exception):
    """The server could not be started, reached or listed."""


@dataclass(frozen=True)
class TestResult:
    test: TestCase
    elapsed_ms: float | None
    failures: list[str]

    @property
    def passed(self) -> bool:
        return not self.failures


async def fetch_tools(server: ServerConfig) -> list[Tool]:
    tools: list[Tool] = []
    try:
        async with _session(server) as (_, listed):
            tools = listed
    except ServerError:
        raise
    except Exception as exc:
        raise ServerError(describe(exc)) from exc
    return tools


async def run_suite(suite: Suite) -> list[TestResult]:
    results: list[TestResult] = []
    try:
        async with _session(suite.server) as (client, tools):
            names = {tool.name for tool in tools}
            for test in suite.tests:
                results.append(await _run_test(client, test, names))
    except ServerError:
        raise
    except Exception as exc:
        # A transport failure cancels the loop above, so the unfinished tests are reported here.
        remaining = suite.tests[len(results) :]
        if not remaining:
            raise ServerError(f"error while disconnecting: {describe(exc)}") from exc
        results += [TestResult(test, None, [f"connection lost: {describe(exc)}"]) for test in remaining]
    return results


async def _run_test(client: Client, test: TestCase, tool_names: set[str]) -> TestResult:
    if test.tool not in tool_names:
        return TestResult(test, None, [f"server does not expose a tool named '{test.tool}'"])

    start = time.perf_counter()
    try:
        result = await client.call_tool(
            test.tool, test.arguments, read_timeout_seconds=test.timeout_ms / 1000
        )
    except RequestTimeoutError:
        return TestResult(test, _since(start), [f"no response within {test.timeout_ms:g} ms"])
    except ConnectionClosedError as exc:
        return TestResult(test, _since(start), [f"connection lost: {describe(exc)}"])
    except MCPError as exc:
        # Servers may reject bad input with a protocol error rather than an error result.
        result = CallToolResult(content=[TextContent(text=exc.message)], is_error=True)
    except Exception as exc:
        return TestResult(test, _since(start), [describe(exc)])
    elapsed = _since(start)
    return TestResult(test, elapsed, check_result(test.expect, result, elapsed))


def _since(start: float) -> float:
    return (time.perf_counter() - start) * 1000


@asynccontextmanager
async def _session(server: ServerConfig) -> AsyncIterator[tuple[Client, list[Tool]]]:
    timeout = server.connect_timeout_ms / 1000
    # Negotiation can take two requests: a probe, then a fallback handshake if it goes unanswered.
    client = Client(_transport(server), read_timeout_seconds=timeout / 2)
    connected = False
    try:
        async with asyncio.timeout(timeout) as deadline, client:
            tools = await _list_tools(client)
            deadline.reschedule(None)
            connected = True
            yield client, tools
    except Exception as exc:
        if connected:
            raise
        reason = f"no response within {server.connect_timeout_ms:g} ms" if _timed_out(exc) else describe(exc)
        raise ServerError(f"cannot connect to server: {reason}") from exc


def _transport(server: ServerConfig) -> StdioServerParameters | AbstractAsyncContextManager[Any]:
    if server.command is not None:
        return StdioServerParameters(
            command=server.command, args=server.args, env=server.env, cwd=server.cwd
        )
    assert server.url is not None
    if server.transport == "sse":
        return sse_client(server.url, headers=server.headers)
    return _http_transport(server.url, server.headers)


@asynccontextmanager
async def _http_transport(url: str, headers: dict[str, str]) -> AsyncIterator[Any]:
    # Per-request deadlines are enforced by the MCP client, not by the HTTP read timeout.
    timeout = httpx2.Timeout(30, read=None)
    async with (
        httpx2.AsyncClient(headers=headers, timeout=timeout) as http,
        streamable_http_client(url, http_client=http, keep_open_on_network_error=True) as streams,
    ):
        yield streams


async def _list_tools(client: Client) -> list[Tool]:
    tools: list[Tool] = []
    cursor = None
    while True:
        page = await client.list_tools(cursor=cursor)
        tools += page.tools
        cursor = page.next_cursor
        if cursor is None:
            return tools


def _root_cause(exc: BaseException) -> BaseException:
    while isinstance(exc, BaseExceptionGroup):
        exc = exc.exceptions[0]
    return exc


def _timed_out(exc: BaseException) -> bool:
    return isinstance(_root_cause(exc), (TimeoutError, RequestTimeoutError))


def describe(exc: BaseException) -> str:
    exc = _root_cause(exc)
    if isinstance(exc, ConnectionClosedError) and exc.__cause__ is not None:
        exc = exc.__cause__
    return str(exc) or type(exc).__name__
