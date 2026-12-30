"""Détecter les réunions et dates limites dans les mails Gmail archivés."""

import argparse
import json
import sys
from pathlib import Path
from time import sleep

import httpx
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import upgrade_database
from app.gmail_mobile_reminders import deliver_due, mobile_enabled, set_mobile_delivery
from app.gmail_reminders import scan_gmail
from app.history import Conflict
from app.local_vault import open_history
from app.models import User


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", default="smartnotify")
    parser.add_argument("--watch", action="store_true")
    parser.add_argument(
        "--enable-mobile",
        action="store_true",
        help="Activer l’envoi des rappels au compte Gmail associé.",
    )
    args = parser.parse_args()
    db = None
    try:
        db = open_history()
        if db is None:
            raise ValueError("L’historique local SmartNotify est indisponible.")
        upgrade_database(db)
        with db.sessions() as session:
            owner = session.scalar(select(User.id).where(User.username == args.owner))
        if owner is None:
            raise ValueError("Ce compte SmartNotify est introuvable.")
        if args.enable_mobile:
            set_mobile_delivery(db, owner, True)
        if args.watch:
            print("Surveillance des rappels Gmail active.", flush=True)
        with httpx.Client(
            timeout=httpx.Timeout(25, connect=8), trust_env=False
        ) as http:
            while True:
                totals = scan_gmail(db, owner)
                if mobile_enabled(db, owner):
                    totals.update(deliver_due(db, owner, http))
                if totals or not args.watch:
                    print(json.dumps(dict(totals)), flush=True)
                if not args.watch:
                    return int(bool(totals.get("error")))
                sleep(15)
    except KeyboardInterrupt:
        return 0
    except (Conflict, ValueError) as error:
        print(str(error), file=sys.stderr, flush=True)
        return 1
    except (OSError, SQLAlchemyError):
        print(
            "La surveillance des rappels a été interrompue.",
            file=sys.stderr,
            flush=True,
        )
        return 1
    finally:
        if db is not None:
            db.engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
