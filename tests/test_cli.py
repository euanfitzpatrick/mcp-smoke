import contextlib
import io
import json
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from mcp_smoke.cli import main

SERVER = Path(__file__).resolve().parent.parent / "examples" / "server.py"
STDIO = {"command": sys.executable, "args": [str(SERVER)]}
ADD = {"tool": "add", "arguments": {"a": 2, "b": 3}, "expect": {"values": {"result": 5}}}


def run(server, tests=(), *flags):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "smoke.yaml"
        # JSON is valid YAML.
        path.write_text(json.dumps({"server": server, "tests": list(tests)}), encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(path), *flags])
    return code, out.getvalue(), err.getvalue()


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextlib.contextmanager
def http_server(transport):
    port = free_port()
    process = subprocess.Popen(
        [sys.executable, str(SERVER), "--transport", transport, "--port", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 60
        while True:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("demo server did not start") from None
                time.sleep(0.05)
        path = "sse" if transport == "sse" else "mcp"
        yield {"url": f"http://127.0.0.1:{port}/{path}", "transport": transport}
    finally:
        process.kill()
        process.wait()


class StdioTests(unittest.TestCase):
    def test_pass(self):
        code, out, _ = run(STDIO, [ADD])
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"PASS +add +add +\d+\.\d ms")
        self.assertIn("1 passed, 0 failed", out)

    def test_failures_do_not_stop_the_run(self):
        slow = {"tool": "wait", "arguments": {"seconds": 0.2}, "expect": {"max_latency_ms": 50}}
        hung = {"tool": "wait", "arguments": {"seconds": 30}, "timeout_ms": 200}
        code, out, _ = run(STDIO, [slow, hung, {"tool": "absent"}, ADD])
        self.assertEqual(code, 1)
        self.assertIn("limit is 50 ms", out)
        self.assertIn("no response within 200 ms", out)
        self.assertIn("does not expose a tool named 'absent'", out)
        self.assertIn("1 passed, 3 failed", out)

    def test_server_crash_fails_remaining_tests(self):
        code, out, _ = run(STDIO, [ADD, {"tool": "crash", "expect": {"error": True}}, ADD])
        self.assertEqual(code, 1)
        self.assertIn("connection lost", out)
        self.assertIn("1 passed, 2 failed", out)

    def test_list_tools(self):
        code, out, _ = run(STDIO, [], "--list-tools")
        self.assertEqual(code, 0)
        tools = {tool["name"]: tool for tool in json.loads(out)}
        self.assertEqual(tools["add"]["inputSchema"]["required"], ["a", "b"])


class ErrorTests(unittest.TestCase):
    def assert_error(self, server, tests, message):
        code, out, err = run(server, tests)
        self.assertEqual((code, out), (2, ""))
        self.assertIn(message, err)

    def test_empty_suite(self):
        self.assert_error(STDIO, [], "no tests defined")

    def test_missing_command(self):
        self.assert_error({"command": "mcp-smoke-absent"}, [ADD], "cannot connect to server")

    def test_command_exits_immediately(self):
        self.assert_error({"command": sys.executable, "args": ["-c", ""]}, [ADD], "cannot connect to server")

    def test_unresponsive_command(self):
        server = {
            "command": sys.executable,
            "args": ["-c", "import sys; sys.stdin.read()"],
            "connect_timeout_ms": 500,
        }
        self.assert_error(server, [ADD], "no response within 500 ms")

    def test_unreachable_url(self):
        for transport in ("sse", "streamable-http"):
            with self.subTest(transport):
                server = {"url": f"http://127.0.0.1:{free_port()}/", "transport": transport}
                self.assert_error(server, [ADD], "cannot connect to server")


class HttpTests(unittest.TestCase):
    def check_transport(self, transport):
        with http_server(transport) as server:
            code, out, _ = run(server, [ADD])
            self.assertEqual(code, 0, out)
            code, out, _ = run(server, [ADD, {"tool": "crash"}, ADD])
            self.assertEqual(code, 1)
            self.assertIn("1 passed, 2 failed", out)

    def test_streamable_http(self):
        self.check_transport("streamable-http")

    def test_sse(self):
        self.check_transport("sse")


if __name__ == "__main__":
    unittest.main()
