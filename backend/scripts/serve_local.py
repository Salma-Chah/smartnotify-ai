"""Démarrer l’API SmartNotify sur la boucle locale."""

import argparse
import os
import secrets
import sys
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from cryptography.fernet import Fernet

from app.config import Settings
from app.db import HistoryDatabase, upgrade_database
from app.demo_data import DEMO_PASSWORD, DEMO_USERNAME, seed_demo
from app.local_vault import open_history
from app.main import create_app
from app.security_hardening import enforce_production_guard


def serve(
    settings: Settings,
    database: HistoryDatabase | None,
    port: int,
    *,
    host: str = "127.0.0.1",
    generated_key: bool,
    demo: bool = False,
) -> None:
    enforce_production_guard(demo=demo)
    trusted_proxies = os.getenv("SMARTNOTIFY_TRUSTED_PROXY_IPS", "").strip()
    print(f"API LOCALE : http://{host}:{port}/docs", flush=True)
    if generated_key:
        print("Clé temporaire de transcription :", settings.api_key, flush=True)
    uvicorn.run(
        create_app(
            settings=settings,
            history_database=database,
            inbound_webhooks=not demo,
            demo_mode=demo,
        ),
        host=host,
        port=port,
        access_log=False,
        proxy_headers=bool(trusted_proxies),
        forwarded_allow_ips=trusted_proxies or "127.0.0.1",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Charger des données fictives dans une base temporaire.",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Adresse d’écoute (127.0.0.1 par défaut en local, 0.0.0.0 dans Docker).",
    )
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Le port doit être compris entre 1024 et 65535.")
    enforce_production_guard(demo=args.demo)
    settings = Settings.from_env()
    generated_key = not settings.api_key
    if generated_key:
        settings = replace(settings, api_key=secrets.token_urlsafe(32))
    if args.demo:
        with TemporaryDirectory(prefix="smartnotify-demo-") as folder:
            database = HistoryDatabase(
                Path(folder) / "demo.sqlite3", Fernet.generate_key().decode()
            )
            try:
                upgrade_database(database)
                seed_demo(database)
                print(
                    f"Démo isolée. Compte local {DEMO_USERNAME} / {DEMO_PASSWORD}",
                    flush=True,
                )
                serve(
                    settings,
                    database,
                    args.port,
                    host=args.host,
                    generated_key=generated_key,
                    demo=True,
                )
            finally:
                database.engine.dispose()
        return

    database = open_history()
    try:
        if database is not None:
            upgrade_database(database)
        serve(
            settings,
            database,
            args.port,
            host=args.host,
            generated_key=generated_key,
        )
    finally:
        if database is not None:
            database.engine.dispose()


if __name__ == "__main__":
    main()
