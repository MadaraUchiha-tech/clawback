"""Runs everything on this computer, with a PostgreSQL of its own in .dev/. For development and for the browser tests.

uv run python dev.py           the API and a worker. Start the website with `npm run dev` in ../web.
uv run python dev.py --built   the same, and the website from ../web/dist, all on http://127.0.0.1:8000
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pixeltable_pgserver
import psycopg
from psycopg.conninfo import make_conninfo
from psycopg.sql import SQL, Identifier, Literal

HERE = Path(__file__).parent


def main() -> None:
    folder = Path(os.environ.get("DEV_DATA", HERE / ".dev"))
    folder.mkdir(parents=True, exist_ok=True)
    server = pixeltable_pgserver.get_server(folder / "postgres", cleanup_mode="stop")
    admin = server.get_uri()
    with psycopg.connect(admin, autocommit=True) as db:
        for role in ("owner", "app"):
            if not db.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [f"clawback_{role}"]).fetchone():
                db.execute(
                    SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(Identifier(f"clawback_{role}"), Literal(role))
                )
        if not db.execute("SELECT 1 FROM pg_database WHERE datname = 'clawback'").fetchone():
            db.execute("CREATE DATABASE clawback OWNER clawback_owner")
    port = os.environ.get("PORT", "8000")
    built = "--built" in sys.argv
    settings = {
        "DEMO": "1",
        "PORT": port,
        "ORIGIN": f"http://127.0.0.1:{port}" if built else "http://localhost:5173",
        "WEBSITE": str(HERE.parent / "web" / "dist") if built else "",
        **os.environ,
        "DATABASE_URL": make_conninfo(admin, dbname="clawback", user="clawback_app", password="app"),
        "ADMIN_DATABASE_URL": make_conninfo(admin, dbname="clawback", user="clawback_owner", password="owner"),
    }

    def clawback(command: str) -> list[str]:
        return [sys.executable, "-m", "clawback", command]

    subprocess.run(clawback("migrate"), env=settings, check=True)
    running = [subprocess.Popen(clawback(command), env=settings) for command in ("serve", "worker")]
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        while all(process.poll() is None for process in running):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)  # a second one would leave some of them running
        for process in running:
            process.terminate()
        for process in running:
            process.wait()


if __name__ == "__main__":
    main()
