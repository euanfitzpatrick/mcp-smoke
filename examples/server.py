"""Demo server used by the sample smoke.yaml and the tests."""

import argparse
import asyncio
import os
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

server = MCPServer("demo")

BOOKS = {
    "978-0141439518": {"title": "Pride and Prejudice", "author": {"name": "Jane Austen"}, "year": 1813},
    "978-0141439600": {"title": "A Tale of Two Cities", "author": {"name": "Charles Dickens"}, "year": 1859},
}


@server.tool()
def add(a: int, b: int) -> int:
    """Add two integers."""
    return a + b


@server.tool()
def get_book(isbn: str) -> dict[str, Any]:
    """Look up a book by ISBN."""
    if isbn not in BOOKS:
        raise ToolError(f"no book with ISBN {isbn}")
    return {"isbn": isbn, **BOOKS[isbn]}


@server.tool(structured_output=False)
def greet(name: str) -> str:
    """Return a plain-text greeting."""
    return f"Hello, {name}"


@server.tool()
async def wait(seconds: float) -> str:
    """Respond after a delay."""
    await asyncio.sleep(seconds)
    return "done"


@server.tool()
def crash() -> str:
    """Terminate the server process."""
    os._exit(3)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--transport", choices=["stdio", "sse", "streamable-http"], default="stdio")
    parser.add_argument("--port", type=int, default=8000)
    options = parser.parse_args()
    if options.transport == "stdio":
        server.run()
    else:
        server.run(options.transport, port=options.port)
