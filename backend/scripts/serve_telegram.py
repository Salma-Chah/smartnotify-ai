"""Démarrer la transcription locale des vocaux d'un bot Telegram dédié."""

import argparse
import os
import sys
from getpass import getpass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from cryptography.fernet import InvalidToken
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.db import HistoryDatabase, upgrade_database
from app.history_auth import (
    AuthenticationError,
    RateLimitExceeded,
    authorize,
    create_user,
    login,
    revoke,
)
from app.local_vault import open_history
from app.models import User
from app.telegram import TelegramAPI, TelegramError, TelegramVoiceConnector
from app.telegram_history import TelegramHistory, TelegramHistoryError, bound_owner
from app.transcription import TranscriptionUnavailableError, WhisperService


def history_owner(db: HistoryDatabase, bot_id: str) -> str:
    saved_owner = bound_owner(db, bot_id)
    if saved_owner is not None:
        return saved_owner
    if not sys.stdin.isatty():
        raise ValueError(
            "Associe d’abord le bot à un compte SmartNotify dans le terminal local."
        )
    with db.sessions() as session:
        has_users = session.scalar(select(User.id).limit(1)) is not None

    if not has_users:
        print(
            "Première utilisation de l’historique. Le nom du compte local sera smartnotify.",
            flush=True,
        )
        password = getpass(
            "Crée le mot de passe de l’historique (12 caractères minimum) : "
        )
        if password != getpass("Confirme le mot de passe : "):
            raise ValueError("Les deux mots de passe diffèrent.")
        return create_user(db, "smartnotify", password)

    username = input("Nom de ton compte SmartNotify local : ")
    token = login(
        db, username, getpass("Mot de passe SmartNotify local : "), "terminal-telegram"
    )
    try:
        return authorize(db, token).user_id
    finally:
        revoke(db, token)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Transcrire en local les vocaux d'un bot Telegram privé."
    )
    parser.add_argument(
        "--check", action="store_true", help="Vérifier le bot sans lire ses messages."
    )
    parser.add_argument(
        "--history",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Archiver les vocaux et les transcriptions dans l’historique local.",
    )
    parser.add_argument(
        "--language",
        choices=("fr", "en", "ar", "auto"),
        default="fr",
        help="Langue du vocal (français par défaut).",
    )
    args = parser.parse_args()
    database = None
    try:
        token = os.getenv("SMARTNOTIFY_TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            if not sys.stdin.isatty():
                parser.error(
                    "Configure SMARTNOTIFY_TELEGRAM_BOT_TOKEN ou lance le script dans un terminal."
                )
            token = getpass("Colle le jeton BotFather ici (saisie masquée) : ").strip()
        configured_chat = (
            ""
            if args.history
            else os.getenv("SMARTNOTIFY_TELEGRAM_CHAT_ID", "").strip()
        )
        chat_id = int(configured_chat) if configured_chat else None
        if chat_id is not None and chat_id <= 0:
            raise ValueError(
                "SMARTNOTIFY_TELEGRAM_CHAT_ID doit être l'identifiant positif d'un chat privé."
            )

        settings = Settings.from_env(
            default_model="small" if args.language == "fr" else "base"
        )
        with httpx.Client(
            base_url="https://api.telegram.org",
            timeout=httpx.Timeout(40, connect=10),
            follow_redirects=False,
            trust_env=False,
        ) as client:
            api = TelegramAPI(token, client)
            username = api.check()
            print(f"Bot connecté : https://t.me/{username}", flush=True)
            if not args.check:
                history = None
                if args.history:
                    if api.bot_id is None:
                        raise TelegramHistoryError(
                            "Telegram n’a pas confirmé l’identifiant du bot."
                        )
                    database = open_history(initialize=True)
                    upgrade_database(database)
                    history = TelegramHistory(
                        database,
                        owner_id=history_owner(database, api.bot_id),
                        bot_id=api.bot_id,
                        username=username,
                    )
                    print(
                        "Historique actif. Seuls les vocaux du chat privé associé sont archivés.",
                        flush=True,
                    )
                print(
                    f"Whisper {settings.model_size} · langue : {args.language}",
                    flush=True,
                )
                print(
                    "SmartNotify AI transcrit tes vocaux localement. Ctrl+C pour arrêter.",
                    flush=True,
                )
                TelegramVoiceConnector(
                    api,
                    settings,
                    WhisperService(settings, beam_size=5),
                    chat_id=chat_id,
                    language=None if args.language == "auto" else args.language,
                    history=history,
                    output=lambda message: print(message, flush=True),
                ).run()
    except (KeyboardInterrupt, EOFError):
        print("\nConnecteur Telegram arrêté.")
    except ValueError as exc:
        print(f"Configuration incorrecte. {exc}", file=sys.stderr)
        return 1
    except (TelegramError, TelegramHistoryError, TranscriptionUnavailableError) as exc:
        print(f"{exc}", file=sys.stderr)
        return 1
    except AuthenticationError:
        print("Identifiants SmartNotify invalides.", file=sys.stderr)
        return 1
    except RateLimitExceeded as exc:
        print(
            f"Trop de tentatives. Réessaie dans {exc.retry_after} s.", file=sys.stderr
        )
        return 1
    except (SQLAlchemyError, InvalidToken, OSError):
        print(
            "Impossible d’ouvrir l’historique. Vérifie le stockage et la clé locale.",
            file=sys.stderr,
        )
        return 1
    finally:
        if database is not None:
            database.engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
