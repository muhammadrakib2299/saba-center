"""Entry point for the bundled local TG Sell backend."""

from app.server.cli import main


if __name__ == "__main__":
    raise SystemExit(main(["serve"]))
