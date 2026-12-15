# save-token-harness (`sth`)

Zero-setup npm CLI and stdio MCP wrapper for [`save-token-harness`](https://pypi.org/project/save-token-harness/).

## Usage

```bash
npx -y save-token-harness init
npx -y save-token-harness doctor
npx -y save-token-harness mcp
npx -y save-token-harness bench --trials 5
```

Or install globally:

```bash
npm install -g save-token-harness
sth --help
```

Requires Python 3.10+ (`pipx install save-token-harness` or `uv`/`uvx` on `PATH`).
