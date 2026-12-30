"""Démarrer le point de réception WhatsApp Business sur la boucle locale."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.db import upgrade_database
from app.local_vault import open_history
from app.models import User
from app.whatsapp import WhatsAppSettings
from app.whatsapp_api import create_webhook_app


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8002)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Le port doit être compris entre 1024 et 65535.")

    database = None
    try:
        config = WhatsAppSettings.from_env()
        if config is None:
            raise ValueError("Configure les variables SMARTNOTIFY_WA_* pour ce pilote.")
        database = open_history()
        if database is None:
            raise ValueError("Active l’historique local SmartNotify pour ce pilote.")
        upgrade_database(database)
        with database.sessions() as session:
            owner = session.scalar(select(User.id).where(User.username == config.owner))
        if owner is None:
            raise ValueError("Le compte SmartNotify configuré est introuvable.")
        uvicorn.run(
            create_webhook_app(database, config),
            host="127.0.0.1",
            port=args.port,
            access_log=False,
            proxy_headers=False,
        )
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    except (SQLAlchemyError, OSError):
        print("Le point de réception WhatsApp est indisponible.", file=sys.stderr)
        return 1
    finally:
        if database is not None:
            database.engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
