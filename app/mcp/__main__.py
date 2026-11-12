"""``python -m app.mcp`` — what an MCP client is told to run."""

from .server import main

if __name__ == "__main__":
    raise SystemExit(main())
