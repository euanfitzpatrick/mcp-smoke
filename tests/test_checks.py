import unittest

from mcp.types import CallToolResult, TextContent

from mcp_smoke.checks import check_result, result_payload
from mcp_smoke.suite import Expectation


def structured(value):
    return CallToolResult(content=[], structured_content=value)


def text(value, is_error=False):
    return CallToolResult(content=[TextContent(text=value)], is_error=is_error)


class CheckTests(unittest.TestCase):
    def check(self, result, elapsed_ms=1.0, **expect):
        return check_result(Expectation(**expect), result, elapsed_ms)

    def test_payload_sources(self):
        self.assertEqual(result_payload(structured({"a": 1})), {"a": 1})
        self.assertEqual(result_payload(text('{"a": 1}')), {"a": 1})
        self.assertEqual(result_payload(text("hello")), "hello")

    def test_required_keys(self):
        result = structured({"a": {"b": [{"c": None}]}, "x.y": 1})
        self.assertEqual(self.check(result, required_keys=["a.b.0.c", "x.y"]), [])
        self.assertEqual(self.check(result, required_keys=["a.b.1"]), ["missing key 'a.b.1'"])
        self.assertEqual(self.check(text("hello"), required_keys=["a"]), ["missing key 'a'"])

    def test_values(self):
        result = structured({"n": 1, "flag": True, "items": [1, {"k": "v"}]})
        self.assertEqual(self.check(result, values={"n": 1.0, "flag": True, "items": [1, {"k": "v"}]}), [])
        self.assertEqual(self.check(result, values={"n": True}), ["'n': expected true, got 1"])
        self.assertEqual(self.check(result, values={"z": None}), ["missing key 'z'"])

    def test_matches(self):
        self.assertEqual(self.check(text("hello"), matches="^h"), [])
        self.assertEqual(self.check(text("hello"), matches="^x"), ['text "hello" does not match /^x/'])
        self.assertEqual(self.check(structured({"n": 42}), matches={"n": "^42$"}), [])
        self.assertEqual(len(self.check(structured({"n": 42}), matches={"n": "^4$", "z": "."})), 2)

    def test_schema(self):
        schema = {"type": "object", "properties": {"n": {"type": "integer"}}}
        self.assertEqual(self.check(structured({"n": 1, "extra": 2}), schema=schema), [])
        self.assertIn("schema: $.n:", self.check(structured({"n": "1"}), schema=schema)[0])
        self.assertEqual(len(self.check(structured({}), schema=False)), 1)

    def test_remote_schema_reference_is_not_fetched(self):
        failures = self.check(structured({}), schema={"$ref": "http://127.0.0.1:9/schema"})
        self.assertIn("cannot resolve $ref", failures[0])

    def test_latency(self):
        self.assertEqual(self.check(text(""), elapsed_ms=5.0, max_latency_ms=5), [])
        self.assertEqual(
            self.check(text(""), elapsed_ms=6.0, max_latency_ms=5), ["took 6.0 ms, limit is 5 ms"]
        )

    def test_errors(self):
        self.assertEqual(self.check(text("boom", is_error=True)), ["tool returned an error: boom"])
        self.assertEqual(self.check(text("boom", is_error=True), error=True, matches="boom"), [])
        self.assertIn("it succeeded", self.check(text("ok"), error=True)[0])


if __name__ == "__main__":
    unittest.main()
