import os
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from mcp_smoke.suite import SuiteError, load_suite

ROOT = Path(__file__).resolve().parent.parent


class LoadSuiteTests(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "smoke.yaml"
            path.write_text(textwrap.dedent(text), encoding="utf-8")
            return load_suite(path)

    def load_expect(self, expect):
        return self.load(f"server: {{command: x}}\ntests: [{{tool: t, expect: {expect}}}]").tests[0].expect

    def assert_invalid(self, text, message):
        with self.assertRaisesRegex(SuiteError, message):
            self.load(text)

    def test_sample_suite_is_valid(self):
        suite = load_suite(ROOT / "smoke.yaml")
        self.assertEqual(suite.server.cwd, ROOT)
        self.assertEqual(len(suite.tests), 4)

    def test_defaults(self):
        test = self.load("server: {command: x}\ntests: [{tool: t}]").tests[0]
        self.assertEqual((test.name, test.arguments, test.timeout_ms), ("t", {}, 30_000))

    def test_timeout_override(self):
        suite = self.load("server: {command: x}\ntimeout_ms: 5\ntests: [{tool: a}, {tool: b, timeout_ms: 7}]")
        self.assertEqual([test.timeout_ms for test in suite.tests], [5, 7])

    def test_dates_stay_strings(self):
        test = self.load("server: {command: x}\ntests: [{tool: t, arguments: {day: 2024-01-31}}]").tests[0]
        self.assertEqual(test.arguments, {"day": "2024-01-31"})

    def test_environment_expansion(self):
        text = "server: {url: 'http://h/', headers: {Authorization: 'Bearer ${SMOKE_TOKEN}'}}"
        with mock.patch.dict(os.environ, {"SMOKE_TOKEN": "abc"}):
            self.assertEqual(self.load(text).server.headers, {"Authorization": "Bearer abc"})
        with mock.patch.dict(os.environ):
            os.environ.pop("SMOKE_TOKEN", None)
            self.assert_invalid(text, "SMOKE_TOKEN is not set")

    def test_invalid_server(self):
        self.assert_invalid("tests: []", "server: must be a mapping")
        self.assert_invalid("server: {}", "exactly one of")
        self.assert_invalid("server: {command: x, url: 'http://h/'}", "exactly one of")
        self.assert_invalid("server: {command: x, headers: {}}", "headers cannot be used with 'command'")
        self.assert_invalid("server: {url: 'ftp://h/'}", "http://")
        self.assert_invalid("server: {url: 'http://h/', transport: ws}", "server.transport")
        self.assert_invalid("server: {command: x, cwd: absent}", "not a directory")

    def test_invalid_expectations(self):
        for expect, message in {
            "{max_latency: 5}": "unknown key 'max_latency'",
            "{max_latency_ms: 0}": "positive number",
            "{max_latency_ms: true}": "positive number",
            "{max_latency_ms: null}": "positive number",
            "{matches: '('}": "invalid regex",
            "{matches: {a: '('}}": "expect.matches.a: invalid regex",
            "{matches: null}": "must be a string",
            "{schema: {type: nonsense}}": "expect.schema",
            "{required_keys: name}": "must be a list",
            "{values: {1: a}}": "quote it",
            "{error: 'yes'}": "true or false",
        }.items():
            with self.subTest(expect), self.assertRaisesRegex(SuiteError, message):
                self.load_expect(expect)

    def test_unreadable_files(self):
        with self.assertRaisesRegex(SuiteError, "cannot read"):
            load_suite(Path("absent.yaml"))
        self.assert_invalid("server: [", "cannot parse")


if __name__ == "__main__":
    unittest.main()
