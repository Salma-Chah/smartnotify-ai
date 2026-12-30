"""Classer l’historique SmartNotify avec le modèle local."""

import argparse
import json
import sys
from pathlib import Path
from time import sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.classification import evaluate
from app.classification_worker import process_history
from app.db import upgrade_database
from app.local_vault import open_history
from app.models import User
from app.personalization import rollback_user_model, train_user_model


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--evaluate",
        action="store_true",
        help="Évaluer le jeu synthétique sans ouvrir l’historique.",
    )
    modes.add_argument(
        "--watch", action="store_true", help="Traiter aussi les nouvelles arrivées."
    )
    modes.add_argument(
        "--train",
        action="store_true",
        help="Entraîner un modèle candidat personnalisé (opt-in) à partir des corrections consenties.",
    )
    modes.add_argument(
        "--rollback",
        action="store_true",
        help="Revenir au modèle précédent ou au baseline.",
    )
    parser.add_argument(
        "--owner", default="smartnotify", help="Compte SmartNotify local à traiter."
    )
    args = parser.parse_args()

    if args.evaluate:
        print(json.dumps(evaluate(), ensure_ascii=False, indent=2))
        return 0

    database = None
    try:
        database = open_history()
        if database is None:
            raise ValueError("L’historique local SmartNotify est indisponible.")
        upgrade_database(database)
        with database.sessions() as session:
            owner = session.scalar(select(User.id).where(User.username == args.owner))
        if owner is None:
            raise ValueError("Ce compte SmartNotify est introuvable dans l’historique.")
        if args.train:
            print(json.dumps(train_user_model(database, owner), ensure_ascii=False, indent=2))
            return 0
        if args.rollback:
            print(json.dumps(rollback_user_model(database, owner), ensure_ascii=False, indent=2))
            return 0
        if args.watch:
            print("Surveillance de l’historique active.", flush=True)
        while True:
            counts = process_history(database, owner)
            if counts or not args.watch:
                print(json.dumps(dict(counts)), flush=True)
            if not args.watch:
                return int(bool(counts.get("error")))
            sleep(5)
    except KeyboardInterrupt:
        return 0
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    except (OSError, SQLAlchemyError):
        print("Le classement de l’historique a été interrompu.", file=sys.stderr)
        return 1
    finally:
        if database is not None:
            database.engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
