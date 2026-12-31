# mcp-smoke

Runs smoke tests against an MCP server from a YAML file. Supports stdio, streamable HTTP and the older HTTP+SSE transport.

## Install

Requires Python 3.11 or later.

```
git clone https://github.com/euanfitzpatrick/mcp-smoke.git
cd mcp-smoke
pip install .
```

## Usage

```
mcp-smoke                       # runs ./smoke.yaml
mcp-smoke path/to/suite.yaml
mcp-smoke --list-tools          # prints tools and input schemas as JSON
```

The included [smoke.yaml](smoke.yaml) runs against the demo server in [examples/server.py](examples/server.py):

```
RESULT  TEST                     TOOL        TIME
------  -----------------------  --------  ------
PASS    adds two numbers         add       8.0 ms
PASS    finds a book             get_book  4.4 ms
PASS    greets by name           greet     3.3 ms
PASS    rejects an unknown ISBN  get_book  3.4 ms

4 passed, 0 failed, 19.1 ms in tool calls
```

| Exit code | Meaning |
| --- | --- |
| 0 | All tests passed |
| 1 | At least one test failed |
| 2 | Invalid arguments or suite file, or the server could not be reached |

Results go to stdout. Errors and the stderr of a stdio server go to stderr.

## Suite file

### Server

Start a stdio server:

```yaml
server:
  command: python
  args: [server.py]
  cwd: .                      # relative to the suite file, which is also the default
  env:
    API_KEY: ${API_KEY}
```

Or connect to a running one:

```yaml
server:
  url: https://example.com/mcp
  transport: streamable-http  # default; use sse for HTTP+SSE servers
  headers:
    Authorization: Bearer ${MCP_TOKEN}
```

`${NAME}` is replaced from the environment in any of these strings except `transport`. An unset variable is an error. A stdio server inherits only basic variables such as `PATH`, so pass anything else through `env`.

`connect_timeout_ms` (default 30000) limits how long the server may take to connect and list its tools.

### Tests

```yaml
timeout_ms: 10000             # per call, default 30000

tests:
  - name: finds a book        # defaults to the tool name
    tool: get_book
    arguments:
      isbn: "978-0141439518"
    timeout_ms: 5000          # overrides the value above
    expect:
      required_keys: [title, author.name]
      values:
        year: 1813
      matches:
        author.name: "Austen$"
      schema:
        type: object
        properties:
          year: {type: integer}
      max_latency_ms: 500
```

All assertions are optional. Without any, a test passes if the tool does not return an error.

| Assertion | Passes when |
| --- | --- |
| `required_keys` | Every key exists |
| `values` | Every key equals the given value |
| `matches` | A regex is found in the text output, or in each given key if a mapping is used |
| `schema` | The result validates against the JSON Schema (draft 2020-12). Properties the schema does not mention are allowed by default |
| `max_latency_ms` | The call took no longer than this |
| `error` | `true`: the tool returned an error. Default `false` |

Assertions apply to the tool's structured content. If there is none, its text output is used, parsed as JSON where possible. For plain text, use `matches` with a single regex.

Keys may be dotted paths, with numbers for list items: `items.0.id`.

Unknown keys in the suite file are rejected, so a misspelt assertion cannot pass unnoticed.

## CI

GitHub Actions, with this repository copied to `tools/mcp-smoke`:

```yaml
- uses: actions/setup-python@v6
  with:
    python-version: "3.13"
- run: pip install ./tools/mcp-smoke
- run: mcp-smoke smoke.yaml
```

## Development

```
pip install -e .
python -m unittest discover tests
```
