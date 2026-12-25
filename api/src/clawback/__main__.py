"""python -m clawback migrate | serve | worker | reset-password EMAIL | openapi"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import signal
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from . import accounts, chores, intake
from .config import Settings
from .db import check_role, grant, migrate, open_pool
from .errors import Problematic
from .web.app import create_app, set_up_logs


def main() -> None:
    parser = argparse.ArgumentParser(prog="clawback")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="create or update the tables")
    commands.add_parser("serve", help="run the API, and the website if it was built")
    commands.add_parser("worker", help="read uploaded invoices")
    commands.add_parser("openapi", help="print the description of the API")
    reset = commands.add_parser("reset-password", help="set a new password and sign the person out everywhere")
    reset.add_argument("email")
    options = parser.parse_args()

    if options.command == "openapi":
        nowhere = create_app(Settings(database_url=""), open_pool("", connect=False))
        print(json.dumps(nowhere.openapi(), indent=1))
        return
    set_up_logs()
    settings = Settings.from_env()
    if options.command == "migrate":
        # The owner of the tables does this. The app itself can use a role that can't change them.
        pool = open_pool(os.environ.get("ADMIN_DATABASE_URL") or settings.database_url, size=1)
        print("\n".join(migrate(pool)) or "Nothing to do.")
        grant(pool, settings.database_url)
        pool.close()
    elif options.command == "serve":
        import uvicorn

        website = os.environ.get("WEBSITE")
        app = create_app(settings, static=Path(website) if website else None)
        uvicorn.run(
            app, host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")), log_config=None
        )
    elif options.command == "worker":
        run_worker(settings)
    else:
        try:
            pool = open_pool(settings.database_url, size=1)
            accounts.reset_password(pool, options.email, getpass.getpass("New password: "))
        except Problematic as error:
            sys.exit(error.message)


def run_worker(settings: Settings) -> None:
    stop = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):  # finish the current invoice first
        signal.signal(name, lambda *_: stop.set())
    pool = open_pool(settings.database_url, size=2)
    check_role(pool)
    logging.getLogger("clawback").info("worker started")
    jobs: list[Callable[[], object]] = [lambda: chores.tidy(pool)]
    if mail := settings.mail:
        jobs.append(lambda: chores.remind(pool, mail.send, settings.origin))
    intake.work_forever(pool, stop.is_set, chores=jobs)
    pool.close()


if __name__ == "__main__":
    main()
