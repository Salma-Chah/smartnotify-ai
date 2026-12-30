"""Préparer des brouillons Gmail dans l’historique SmartNotify."""

import argparse
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic, sleep

import httpx
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import upgrade_database
from app.gmail_drafts import MODEL, OLLAMA, process_draft, queue_drafts
from app.local_vault import open_history
from app.models import User


def model_available(client: httpx.Client) -> bool:
    response = client.get(f"{OLLAMA}/api/tags", timeout=3)
    response.raise_for_status()
    return any(
        entry.get("name") == MODEL for entry in response.json().get("models", [])
    )


@contextmanager
def draft_engine(client: httpx.Client):
    engine = None
    try:
        try:
            available = model_available(client)
        except httpx.ConnectError:
            executable = shutil.which("ollama")
            if executable is None:
                raise ValueError(
                    f"Installe Ollama et son modèle {MODEL} pour générer des brouillons."
                ) from None
            engine = subprocess.Popen(
                [executable, "serve"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=dict(
                    os.environ,
                    OLLAMA_HOST=OLLAMA,
                    OLLAMA_NO_CLOUD="1",
                    OLLAMA_NUM_PARALLEL="1",
                    OLLAMA_MAX_LOADED_MODELS="1",
                ),
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            end = monotonic() + 45
            while True:
                try:
                    available = model_available(client)
                    break
                except (httpx.ConnectError, httpx.TimeoutException):
                    if engine.poll() is not None or monotonic() >= end:
                        raise ValueError(
                            "Le moteur Ollama local n’a pas pu démarrer."
                        ) from None
                    sleep(1)
        if not available:
            raise ValueError(f"Le modèle local {MODEL} est indisponible.")
        yield
    finally:
        if engine is not None and engine.poll() is None:
            engine.terminate()
            try:
                engine.wait(timeout=5)
            except subprocess.TimeoutExpired:
                engine.kill()
                engine.wait()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--owner", default="smartnotify", help="Compte SmartNotify local."
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Traiter aussi les prochains courriels importés.",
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
        since = datetime.now(UTC) - timedelta(hours=24)
        with (
            httpx.Client(
                timeout=httpx.Timeout(100, connect=5), trust_env=False
            ) as client,
            draft_engine(client),
        ):
            if args.watch:
                print("Brouillons Gmail en surveillance.", flush=True)
            while True:
                queue_drafts(db, owner, since)
                while (result := process_draft(db, owner, client)) not in {
                    "idle",
                    "busy",
                }:
                    if result == "generated":
                        print(
                            "Un brouillon Gmail est disponible dans SmartNotify.",
                            flush=True,
                        )
                    elif result == "error":
                        print(
                            "Échec de génération. La file prévoit une reprise.",
                            file=sys.stderr,
                            flush=True,
                        )
                if not args.watch:
                    return 0
                sleep(8)
    except KeyboardInterrupt:
        return 0
    except (OSError, SQLAlchemyError, httpx.HTTPError):
        print("Le service local de brouillons est indisponible.", file=sys.stderr)
        return 1
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    finally:
        if db is not None:
            db.engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
