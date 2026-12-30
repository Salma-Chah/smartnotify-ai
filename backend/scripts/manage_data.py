"""Provision local users and maintain the SQLite history from the terminal."""

import argparse
import sys
from datetime import timedelta
from getpass import getpass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.fernet import InvalidToken
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.db import HistoryDatabase, backup_database, database_path, upgrade_database
from app.history_auth import create_user
from app.local_vault import open_history
from app.models import AuditEvent, AuthSession, Base, RateLimit, utcnow


def rotate_history_keys(database: HistoryDatabase) -> int:
    rows_updated = 0
    with database.sessions.begin() as session:
        for table in Base.metadata.sorted_tables:
            columns = [
                column
                for column in table.columns
                if column.name.endswith("_ciphertext")
            ]
            if not columns:
                continue
            rows = (
                session.execute(select(table.c.id, *columns).order_by(table.c.id))
                .mappings()
                .partitions(10)
            )
            for batch in rows:
                for row in batch:
                    changes = {
                        column.name: database.rotate(row[column.name])
                        for column in columns
                        if row[column.name] is not None
                    }
                    if changes:
                        session.execute(
                            update(table)
                            .where(table.c.id == row["id"])
                            .values(**changes)
                        )
                        rows_updated += 1
    return rows_updated


def purge_metadata(database: HistoryDatabase, days: int) -> int:
    if days < 1:
        raise ValueError("La durée de rétention doit être d’au moins un jour.")
    cutoff = utcnow() - timedelta(days=days)
    with database.sessions.begin() as session:
        deleted = session.execute(
            delete(AuditEvent).where(AuditEvent.created_at < cutoff)
        ).rowcount
        session.execute(delete(AuthSession).where(AuthSession.expires_at < cutoff))
        session.execute(
            delete(RateLimit).where(RateLimit.window < int(cutoff.timestamp()) // 60)
        )
        return deleted


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_subparsers(dest="action", required=True)
    options.add_parser(
        "upgrade", help="Appliquer les migrations de l’historique local."
    )
    user = options.add_parser(
        "create-user", help="Créer un compte local sans privilèges administrateur."
    )
    user.add_argument("username")
    backup = options.add_parser("backup", help="Créer une copie SQLite vérifiée.")
    backup.add_argument("destination", type=Path)
    options.add_parser(
        "rotate-keys", help="Rechiffrer les contenus avec la première clé configurée."
    )
    purge = options.add_parser(
        "purge-audit", help="Purger les anciennes entrées techniques."
    )
    purge.add_argument("--days", type=int, default=30)
    args = parser.parse_args()

    try:
        if args.action == "backup":
            backup_database(database_path(), args.destination)
            print("Sauvegarde valide créée.")
            return 0
        database = open_history()
        if database is None:
            raise ValueError(
                "Configure SMARTNOTIFY_DATA_KEYS avant d’activer l’historique local."
            )
        try:
            upgrade_database(database)
            if args.action == "create-user":
                if not sys.stdin.isatty():
                    raise ValueError(
                        "Lance la création du compte dans un terminal interactif."
                    )
                password = getpass("Mot de passe local : ")
                if password != getpass("Confirme le mot de passe : "):
                    raise ValueError("Les deux mots de passe diffèrent.")
                create_user(database, args.username, password)
                print("Compte local créé.")
            elif args.action == "rotate-keys":
                print(f"{rotate_history_keys(database)} lignes rechiffrées.")
            elif args.action == "purge-audit":
                print(
                    f"{purge_metadata(database, args.days)} événements d’audit purgés."
                )
            else:
                print("Migrations appliquées.")
        finally:
            database.engine.dispose()
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    except IntegrityError:
        print(
            "Le compte existe déjà ou une contrainte de la base a été refusée.",
            file=sys.stderr,
        )
        return 1
    except (SQLAlchemyError, InvalidToken, OSError):
        print(
            "Opération impossible. Vérifie le chemin SQLite et les clés configurées.",
            file=sys.stderr,
        )
        return 1
    except (KeyboardInterrupt, EOFError):
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
