"""Unified local/hosted worker supervisor with graceful shutdown and single heavy-model slot."""

from __future__ import annotations

import argparse
import json
import signal
import sys
from pathlib import Path
from time import sleep

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.assistant_service import extract_tasks_for_message, process_draft_jobs
from app.classification_worker import process_history
from app.db import upgrade_database
from app.extraction_worker import process_extractions
from app.gmail_reminders import scan_gmail
from app.local_vault import open_history
from app.models import ConnectedSource, Message, Task, User, utcnow
from app.observability import technical_metrics
from app.security_hardening import enforce_production_guard, enforce_retention
from app.web_push import deliver_due_push_reminders

_RUNNING = True


def _stop(_sig, _frame) -> None:
    global _RUNNING
    _RUNNING = False


def extract_multichannel_tasks(db, owner_id: str, *, limit: int = 50) -> int:
    """Run canonical task extraction for recent non-Gmail text messages."""
    with db.sessions() as session:
        ids = session.scalars(
            select(Message.id)
            .join(ConnectedSource, ConnectedSource.id == Message.source_id)
            .where(
                Message.user_id == owner_id,
                ConnectedSource.kind.in_(("telegram", "whatsapp_business", "manual")),
                Message.content_state != "missing",
                ~select(Task.id)
                .where(Task.message_id == Message.id, Task.user_id == owner_id)
                .exists(),
            )
            .order_by(Message.received_at.desc())
            .limit(limit)
        ).all()
    created = 0
    for mid in ids:
        created += extract_tasks_for_message(db, owner_id, mid)
    return created


def run_cycle(db, owner_id: str) -> dict:
    """Execute one bounded, idempotent worker cycle (extraction -> classification -> tasks/reminders -> async drafts -> push -> retention)."""
    ext = dict(process_extractions(db, owner_id))
    cls = dict(process_history(db, owner_id))
    rem = dict(scan_gmail(db, owner_id))
    multi_tasks = extract_multichannel_tasks(db, owner_id)
    drafts = process_draft_jobs(db, owner_id)
    push = dict(deliver_due_push_reminders(db, owner_id))
    retention = enforce_retention(db, owner_id)
    return {
        "timestamp": utcnow().isoformat(),
        "owner_id": owner_id,
        "extraction": ext,
        "classification": cls,
        "reminders": rem,
        "multichannel_tasks": multi_tasks,
        "drafts": drafts,
        "push": push,
        "retention": retention,
        "metrics": technical_metrics(db, owner_id),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", default="smartnotify")
    parser.add_argument(
        "--all-users",
        action="store_true",
        help="Traiter tous les comptes actifs (mode hébergé multi-utilisateurs).",
    )
    parser.add_argument("--once", action="store_true", help="Exécuter un seul cycle puis quitter.")
    parser.add_argument("--interval", type=int, default=15, help="Pause entre cycles (secondes).")
    args = parser.parse_args()

    enforce_production_guard()
    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    db = open_history()
    if db is None:
        print("Coffre ou SMARTNOTIFY_DATA_KEYS indisponible.", file=sys.stderr)
        return 1
    try:
        upgrade_database(db)
        while _RUNNING:
            with db.sessions() as session:
                if args.all_users:
                    owner_ids = list(session.scalars(select(User.id)).all())
                else:
                    found = session.scalar(select(User.id).where(User.username == args.owner))
                    owner_ids = [found] if found else []
            if not owner_ids and not args.all_users:
                print(f"Compte introuvable : {args.owner}", file=sys.stderr)
                return 1
            for owner_id in owner_ids:
                report = run_cycle(db, owner_id)
                print(json.dumps(report, ensure_ascii=True), flush=True)
            if args.once:
                return 0
            sleep(max(1, args.interval))
        return 0
    finally:
        db.engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
