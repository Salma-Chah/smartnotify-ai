"""Authorize and synchronize Gmail on this computer."""

import argparse
import sys
from getpass import getpass
from pathlib import Path
from time import sleep

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from cryptography.fernet import InvalidToken
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.db import upgrade_database
from app.gmail import GmailClient
from app.gmail_history import GmailAccount, GmailStore, connect_account, gmail_sources
from app.gmail_oauth import (
    DesktopClient,
    GmailAuthRequired,
    GmailError,
    await_google_consent,
    get_tokens,
    revoke_google,
)
from app.gmail_sync import sync_once
from app.history import NotFound
from app.history_auth import (
    AuthenticationError,
    RateLimitExceeded,
    authorize,
    login,
    revoke,
)
from app.local_vault import open_history
from app.models import User


def local_owner(db) -> str:
    if not sys.stdin.isatty():
        raise GmailError(
            "Utilise le lanceur dans un terminal pour identifier ton compte SmartNotify."
        )
    token = login(
        db,
        input("Compte SmartNotify : "),
        getpass("Mot de passe SmartNotify : "),
        "terminal-gmail",
    )
    try:
        return authorize(db, token).user_id
    finally:
        revoke(db, token)


def selected_sources(db, user_id: str, requested: str | None) -> list[str]:
    sources = [
        source.id
        for source, _ in gmail_sources(db, user_id)
        if source.enabled and (requested is None or source.id == requested)
    ]
    if not sources:
        raise GmailError("Aucun compte Gmail actif pour ce compte SmartNotify.")
    return sources


def run_sync(
    db, user_id: str, sources: list[str], client: httpx.Client, *, interval: int | None
) -> None:
    blocked: set[str] = set()
    delays: dict[str, int] = {}
    pending = set(sources)
    while pending:
        next_delay = interval or 1
        for source_id in sources:
            if source_id in blocked:
                continue
            store = GmailStore(db, user_id, source_id)
            try:
                result = sync_once(store, client)
                delays.pop(source_id, None)
                if result.imported:
                    print(
                        f"{result.imported} messages ajoutés à l’historique.",
                        flush=True,
                    )
                if result.busy and interval is None:
                    raise GmailError(
                        "Cette source Gmail est désactivée ou déjà en cours de synchronisation."
                    )
                if result.more_pending:
                    next_delay = min(next_delay, 2)
                else:
                    pending.discard(source_id)
            except GmailAuthRequired as error:
                if interval is None:
                    raise
                blocked.add(source_id)
                pending.discard(source_id)
                print(str(error), flush=True)
            except GmailError as error:
                if interval is None:
                    raise
                delay = min(900, delays.get(source_id, 15) * 2)
                delays[source_id] = delay
                next_delay = max(next_delay, delay, error.retry_after or 0)
                print(f"{error} Nouvel essai dans {next_delay} s.", flush=True)
        if interval is not None:
            pending.update(
                source_id for source_id in sources if source_id not in blocked
            )
        if pending:
            sleep(next_delay)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    connect = actions.add_parser(
        "connect", help="Associer et synchroniser un compte Gmail."
    )
    connect.add_argument("--credentials", type=Path, required=True)
    connect.add_argument("--email", required=True)
    connect.add_argument("--once", action="store_true", help="Importer puis quitter.")
    sync = actions.add_parser("sync", help="Reprendre les importations.")
    sync.add_argument("--source")
    sync.add_argument("--watch", action="store_true")
    sync.add_argument(
        "--owner", help="Compte SmartNotify local à synchroniser en arrière-plan."
    )
    actions.add_parser("status", help="Afficher les sources du compte local.")
    disconnect = actions.add_parser(
        "disconnect", help="Arrêter la collecte et révoquer l’accès Google."
    )
    disconnect.add_argument("--source", required=True)
    args = parser.parse_args()
    db = None
    try:
        db = open_history()
        if db is None:
            raise GmailError(
                "Active d’abord l’historique SmartNotify et crée ton compte local."
            )
        upgrade_database(db)
        if args.action == "sync" and args.owner is not None:
            with db.sessions() as session:
                user_id = session.scalar(
                    select(User.id).where(User.username == args.owner)
                )
            if user_id is None:
                raise GmailError(
                    "Ce compte SmartNotify est introuvable dans l’historique."
                )
        else:
            user_id = local_owner(db)
        with httpx.Client(
            timeout=httpx.Timeout(35, connect=10),
            follow_redirects=False,
            trust_env=False,
        ) as http:
            if args.action == "connect":
                email = args.email.strip().casefold()
                if "@" not in email or not 3 <= len(email) <= 254:
                    raise GmailError(
                        "Renseigne l’adresse exacte du compte Gmail à associer."
                    )
                config = DesktopClient.from_file(args.credentials)
                print(
                    "Google va ouvrir le consentement Gmail en lecture seule dans ton navigateur.",
                    flush=True,
                )
                code, verifier, redirect = await_google_consent(config, email)
                tokens = get_tokens(
                    http, config, code=code, verifier=verifier, redirect=redirect
                )
                actual, _ = GmailClient(http, config, tokens).profile()
                if actual != email:
                    raise GmailAuthRequired(
                        "Le compte choisi chez Google diffère de l’adresse demandée."
                    )
                source = connect_account(
                    db, user_id, GmailAccount(actual, config, tokens)
                )
                print(
                    "Autorisation Gmail confirmée. Synchronisation des messages reçus.",
                    flush=True,
                )
                run_sync(
                    db, user_id, [source], http, interval=None if args.once else 120
                )
            elif args.action == "sync":
                run_sync(
                    db,
                    user_id,
                    selected_sources(db, user_id, args.source),
                    http,
                    interval=120 if args.watch else None,
                )
                print("Synchronisation terminée.")
            elif args.action == "disconnect":
                store = GmailStore(db, user_id, args.source)
                account = store.pause()
                if account is not None:
                    revoke_google(http, account.tokens.refresh_token)
                    store.clear_credentials()
                print("Collecte Gmail arrêtée et accès Google révoqué.")
            else:
                for source, state in gmail_sources(db, user_id):
                    status = "actif" if source.enabled else "désactivé"
                    print(
                        f"{source.id} | {db.decrypt(source.label_ciphertext)} | {status} | "
                        f"dernière synchro : {state.last_synced_at or 'en attente'}"
                    )
    except (KeyboardInterrupt, EOFError):
        print("\nConnecteur Gmail arrêté.")
    except (GmailError, RateLimitExceeded) as error:
        print(str(error) or "Réessaie plus tard.", file=sys.stderr)
        return 1
    except AuthenticationError:
        print("Identifiants SmartNotify invalides.", file=sys.stderr)
        return 1
    except (SQLAlchemyError, InvalidToken, NotFound, OSError):
        print("Le stockage ou la source Gmail est indisponible.", file=sys.stderr)
        return 1
    finally:
        if db is not None:
            db.engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
