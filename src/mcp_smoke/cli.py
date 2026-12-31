import argparse
import asyncio
import json
import sys
from pathlib import Path

from mcp.types import Tool

from mcp_smoke import __version__
from mcp_smoke.runner import ServerError, TestResult, fetch_tools, run_suite
from mcp_smoke.suite import SuiteError, load_suite

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_ERROR = 2
MAX_MESSAGE = 300


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    # Legacy Windows code pages cannot encode every character a server may return.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")

    try:
        suite = load_suite(args.suite)
        if args.list_tools:
            print(format_tools(asyncio.run(fetch_tools(suite.server))))
            return EXIT_OK
        if not suite.tests:
            raise SuiteError("tests: no tests defined")
        results = asyncio.run(run_suite(suite))
    except (SuiteError, ServerError) as exc:
        print(f"mcp-smoke: error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        return 130

    print(format_results(results))
    return EXIT_OK if all(result.passed for result in results) else EXIT_FAILED


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="mcp-smoke", description="Run smoke tests against an MCP server.")
    parser.add_argument(
        "suite", nargs="?", type=Path, default=Path("smoke.yaml"), help="suite file (default: smoke.yaml)"
    )
    parser.add_argument(
        "--list-tools", action="store_true", help="print the server's tools and input schemas as JSON, then exit"
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser.parse_args(argv)


def format_tools(tools: list[Tool]) -> str:
    return json.dumps(
        [
            {"name": tool.name, "description": tool.description, "inputSchema": tool.input_schema}
            for tool in tools
        ],
        indent=2,
    )


def format_results(results: list[TestResult]) -> str:
    rows = [("RESULT", "TEST", "TOOL", "TIME")]
    for result in results:
        elapsed = "-" if result.elapsed_ms is None else f"{result.elapsed_ms:.1f} ms"
        status = "PASS" if result.passed else "FAIL"
        rows.append((status, _one_line(result.test.name), _one_line(result.test.tool), elapsed))

    widths = [max(len(row[i]) for row in rows) for i in range(4)]
    rows.insert(1, tuple("-" * width for width in widths))
    lines = [
        f"{status:<{widths[0]}}  {name:<{widths[1]}}  {tool:<{widths[2]}}  {elapsed:>{widths[3]}}"
        for status, name, tool, elapsed in rows
    ]

    failed = [result for result in results if not result.passed]
    if failed:
        lines += ["", "Failures:"]
        for result in failed:
            lines.append(f"  {_one_line(result.test.name)}")
            lines += [f"    - {_one_line(failure)}" for failure in result.failures]

    total_ms = sum(result.elapsed_ms or 0 for result in results)
    lines += ["", f"{len(results) - len(failed)} passed, {len(failed)} failed, {total_ms:.1f} ms in tool calls"]
    return "\n".join(lines)


def _one_line(text: str) -> str:
    """Collapse whitespace and escape control characters so server output cannot break the table."""
    text = "".join(c if c.isprintable() else f"\\x{ord(c):02x}" for c in " ".join(text.split()))
    return text if len(text) <= MAX_MESSAGE else text[: MAX_MESSAGE - 3] + "..."
