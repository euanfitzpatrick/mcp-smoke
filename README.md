<div align="center">

# MCP Smoke Test

Smoke tests for MCP servers, defined in YAML.

[![CI](https://img.shields.io/github/actions/workflow/status/euanfitzpatrick/mcp-smoke/ci.yml?branch=main&label=CI)](https://github.com/euanfitzpatrick/mcp-smoke/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab)](pyproject.toml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue)](LICENSE)
[![Transports: stdio, HTTP, SSE](https://img.shields.io/badge/transports-stdio%20%7C%20HTTP%20%7C%20SSE-555)](#server)

<img src="docs/run.svg" alt="mcp-smoke running the sample suite: four tests pass" width="695">

</div>

## Overview

`mcp-smoke` starts or connects to an MCP server, calls the tools listed in a YAML file and checks each result. It prints a summary table and exits non-zero on failure, so it can gate a CI job.

- Works over stdio, streamable HTTP and the older HTTP+SSE transport
- Checks required keys, exact values, regex matches, JSON Schema, latency and expected errors
- Times each tool call
- Lists a server's tools and input schemas as JSON
- Rejects unknown keys in the suite file, so a misspelt assertion cannot pass unnoticed

## Quick start

Requires Python 3.11 or later.

```sh
git clone https://github.com/euanfitzpatrick/mcp-smoke.git
cd mcp-smoke
pip install .
mcp-smoke
```

This runs the included [smoke.yaml](smoke.yaml) against the demo server in [examples/server.py](examples/server.py). To test your own server, create a `smoke.yaml`:

```yaml
server:
  command: python
  args: [server.py]

tests:
  - name: finds a book
    tool: get_book
    arguments:
      isbn: "978-0141439518"
    expect:
      required_keys: [title, author.name]
      max_latency_ms: 500
```

## Reference

### Command line

```
mcp-smoke [-h] [--list-tools] [--version] [suite]
```

| Argument | Description |
| --- | --- |
| `suite` | Suite file. Default `smoke.yaml` |
| `--list-tools` | Print the server's tools and input schemas as JSON, then exit |
| `--version` | Print the version, then exit |
| `-h`, `--help` | Print usage, then exit |

| Exit code | Meaning |
| --- | --- |
| `0` | All tests passed, or the tools were listed |
| `1` | At least one test failed |
| `2` | Invalid arguments or suite file, or the server could not be reached |
| `130` | Interrupted |

Results go to stdout. Errors and the stderr of a stdio server go to stderr.

### Suite

| Key | Default | Description |
| --- | --- | --- |
| `server` | required | How to reach the server |
| `tests` | required | List of tests. Optional with `--list-tools` |
| `timeout_ms` | `30000` | Time limit for each tool call |

### Server

Set either `command` or `url`.

| Key | Used with | Default | Description |
| --- | --- | --- | --- |
| `command` | stdio | | Executable to start |
| `args` | `command` | `[]` | Command arguments |
| `env` | `command` | `{}` | Extra environment variables |
| `cwd` | `command` | `.` | Working directory, relative to the suite file |
| `url` | HTTP | | Server endpoint |
| `transport` | `url` | `streamable-http` | `streamable-http` or `sse` |
| `headers` | `url` | `{}` | HTTP headers |
| `connect_timeout_ms` | both | `30000` | Time limit for connecting and listing tools |

### Environment variables

`${NAME}` is replaced from the environment in `command`, `args`, `env`, `cwd`, `url` and `headers`. An unset variable is an error.

A stdio server inherits only basic variables such as `PATH`. Pass anything else through `env`.

### Tests

| Key | Default | Description |
| --- | --- | --- |
| `tool` | required | Tool to call |
| `name` | tool name | Label in the results |
| `arguments` | `{}` | Tool input |
| `timeout_ms` | suite value | Time limit for this call |
| `expect` | `{}` | Assertions. If empty, the test passes unless the tool returns an error |

### Assertions

| Key | Value | Passes when |
| --- | --- | --- |
| `required_keys` | list of keys | Every key exists |
| `values` | mapping of key to value | Every key equals its value |
| `matches` | regex, or mapping of key to regex | The regex is found in the text output, or in each key's value |
| `schema` | JSON Schema (draft 2020-12) | The result validates. Properties the schema does not mention are allowed by default |
| `max_latency_ms` | number | The call took no longer than this |
| `error` | `true` or `false` (default) | The tool did, or did not, return an error |

Assertions apply to the tool's structured content. If there is none, its text output is used, parsed as JSON where possible. For plain text, use `matches` with a single regex.

Keys may be dotted paths, with numbers for list items: `items.0.id`.

Each failed assertion is reported under the table. This run uses [examples/failing.yaml](examples/failing.yaml), which fails on purpose:

<img src="docs/failures.svg" alt="mcp-smoke reporting three failed tests and the reason for each" width="695">

## Architecture

```mermaid
flowchart LR
    yaml[smoke.yaml] --> suite["suite.py<br>parse and validate"]
    suite --> runner["runner.py<br>connect, call, time"]
    runner <-->|"stdio, HTTP or SSE"| server[MCP server]
    runner --> checks["checks.py<br>evaluate assertions"]
    checks --> cli["cli.py<br>print results"]
    cli --> output["Summary table<br>and exit code"]
```

Tests run in order over a single connection. A failed test does not stop the run. If the connection is lost, the remaining tests are reported as failed.

## Examples

### Remote server with a token

```yaml
server:
  url: https://example.com/mcp
  headers:
    Authorization: Bearer ${MCP_TOKEN}

tests:
  - tool: search
    arguments: {query: test}
    expect:
      schema:
        type: object
        required: [items]
        properties:
          items: {type: array, minItems: 1}
```

### Expected error

```yaml
- name: rejects an unknown ISBN
  tool: get_book
  arguments: {isbn: "000"}
  expect:
    error: true
    matches: "no book with ISBN 000"
```

### List tools

<img src="docs/list-tools.svg" alt="mcp-smoke printing tool names, descriptions and input schemas as JSON" width="695">

### GitHub Actions

```yaml
- uses: actions/checkout@v7
- uses: actions/setup-python@v7
  with:
    python-version: "3.14"
- run: pip install git+https://github.com/euanfitzpatrick/mcp-smoke.git
- run: mcp-smoke smoke.yaml
```

## Limitations

- Only tools are tested, not resources or prompts.
- Assertions cover structured content and text. Images and other content types are ignored.
- Latency is a single measurement that includes transport time. Allow some headroom in `max_latency_ms`.
- There is no interactive OAuth flow. Pass a token through `headers`.
- Stdio servers built on version 1.x of the Python MCP SDK may log a validation error to stderr during connection. It does not affect the results.

## Security

- A suite file can run any command through `server.command`. Only run suites you trust.
- Tests make real tool calls. Use a test environment for tools that change data.
- Keep secrets out of the suite file by using `${NAME}`.
- Failure messages include tool output, which may end up in CI logs. Connection errors may include the server URL, so send tokens in `headers`, not in the URL.
- Remote `$ref` targets in schemas are not fetched.

## Contributing

Issues and pull requests are welcome. Run the tests before submitting a change:

```sh
pip install -e .
python -m unittest discover tests
```

Changes in behaviour should come with a test.

## Licence

[MIT](LICENSE)

<div align="center">
<br>
<sub><a href="https://github.com/euanfitzpatrick/mcp-smoke">mcp-smoke</a> | <a href="https://github.com/euanfitzpatrick/mcp-smoke/issues">Issues</a> | <a href="LICENSE">MIT Licence</a></sub>
</div>
