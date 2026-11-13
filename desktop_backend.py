"""Entry point for the bundled local Saba Center backend."""

from app.server.cli import main

if __name__ == "__main__":
    raise SystemExit(main(["serve"]))
