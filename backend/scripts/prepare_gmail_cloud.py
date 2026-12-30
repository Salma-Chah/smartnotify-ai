"""Prepare a private Apps Script install and confirm its Gmail handover."""

import argparse
import json
import re
import sys
from html import escape
from pathlib import Path
from secrets import token_hex
from time import monotonic, sleep

import httpx
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.gmail import GmailClient, identifier
from app.gmail_history import GmailAccount, GmailStore, gmail_sources
from app.gmail_mobile_reminders import set_mobile_delivery
from app.gmail_oauth import GmailError
from app.gmail_reminder_sync import (
    begin_handover_to_cloud,
    build_delivery_key,
    confirm_cloud_active,
    get_reminder_offsets,
    stable_reminder_id,
)
from app.local_vault import open_history
from app.models import Message, Reminder, Task, User, utcnow

PROJECT = Path(__file__).resolve().parents[2]
TEMPLATE = PROJECT / "cloud" / "gmail_reminders"


def reminders_for_cloud(db, owner: str, source: str) -> list[dict]:
    now = utcnow()
    with db.sessions() as session:
        rows = session.execute(
            select(Task, Reminder, Message.remote_id)
            .join(Message, Message.id == Task.message_id)
            .outerjoin(Reminder, Reminder.task_id == Task.id)
            .where(
                Task.user_id == owner,
                Task.detected_kind.is_not(None),
                Message.source_id == source,
            )
        ).all()
    items = []
    for task, reminder, message_id in rows:
        remote_id = identifier(message_id)
        sid = (
            reminder.stable_id
            if reminder and reminder.stable_id
            else stable_reminder_id(owner, source, remote_id, task.detected_kind)
        )
        version = reminder.version if reminder else 1
        dkey = (
            reminder.delivery_key
            if reminder and reminder.delivery_key
            else build_delivery_key(sid, version)
        )
        if task.state == "cancelled" or (reminder and reminder.state == "cancelled"):
            status = "cancelled"
        elif reminder and reminder.mobile_state in {"sent", "sending", "unknown"}:
            status = reminder.mobile_state
        elif (
            task.state == "open"
            and task.due_at
            and task.due_at > now
            and reminder
            and reminder.state == "scheduled"
        ):
            status = "scheduled"
        else:
            status = "ignored"
        items.append(
            {
                "id": remote_id,
                "stableId": sid,
                "kind": task.detected_kind,
                "occurrence": 1,
                "version": version,
                "deliveryKey": dkey,
                "status": status,
                "tombstone": status == "cancelled",
                "at": int(now.timestamp() * 1000),
                "due": int(task.due_at.timestamp() * 1000)
                if status == "scheduled" and task.due_at
                else None,
                "fire": int(reminder.fire_at.timestamp() * 1000)
                if status == "scheduled" and reminder
                else None,
                "dayOnly": bool(task.date_only),
            }
        )
    return items


def prepare(
    db, owner: str, source: str, account: GmailAccount, folder: Path, state_path: Path
) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    prior = (
        json.loads(state_path.read_text(encoding="utf-8"))
        if state_path.is_file()
        else {}
    )
    if prior and prior.get("source") != source:
        raise ValueError("Le dossier d’activation appartient à un autre compte Gmail.")
    marker = prior.get("marker") or token_hex(6).upper()
    begin_handover_to_cloud(db, owner, source, sync_channel_ready=False)
    items = reminders_for_cloud(db, owner, source)
    offsets = get_reminder_offsets(db, owner)
    serialized = json.dumps(
        {
            "account": account.email.casefold(),
            "marker": marker,
            "offsets": {
                "meetingMinutes": offsets.meeting_minutes,
                "deadlineHours": offsets.deadline_hours,
                "dateOnlyHour": offsets.date_only_hour,
                "dateOnlyMinute": offsets.date_only_minute,
            },
            "reminders": items,
            "exportedAt": int(utcnow().timestamp() * 1000),
        },
        ensure_ascii=True,
    )
    template = (TEMPLATE / "Code.gs").read_text(encoding="utf-8")
    code = template.replace("const SETUP = null;", f"const SETUP = {serialized};", 1)
    manifest = (TEMPLATE / "appsscript.json").read_text(encoding="utf-8")
    (folder / "Code.gs").write_text(code, encoding="utf-8")
    (folder / "appsscript.json").write_text(manifest, encoding="utf-8")
    setup = (TEMPLATE / "install.html").read_text(encoding="utf-8")
    for placeholder, value in {
        "{{CODE}}": code,
        "{{MANIFEST}}": manifest,
        "{{COUNT}}": str(sum(item["status"] == "scheduled" for item in items)),
    }.items():
        setup = setup.replace(placeholder, escape(value))
    (folder / "Installation.html").write_text(setup, encoding="utf-8")
    state_path.write_text(
        json.dumps({**prior, "marker": marker, "source": source}), encoding="utf-8"
    )
    print(
        f"{sum(item['status'] == 'scheduled' for item in items)} rappels à reprendre."
    )
    print(folder / "Installation.html")


def verify(
    db, owner: str, source: str, state, account: GmailAccount, state_path: Path
) -> bool:
    if not state_path.is_file():
        raise ValueError("Prépare d’abord le dossier Apps Script.")
    setup = json.loads(state_path.read_text(encoding="utf-8"))
    marker = setup.get("marker", "")
    if setup.get("source") != source or not re.fullmatch(r"[A-F0-9]{12}", marker):
        raise ValueError("Le dossier Apps Script n’appartient pas au compte configuré.")
    if setup.get("verified") is True:
        return True
    store = GmailStore(db, owner, source)
    with httpx.Client(timeout=httpx.Timeout(20, connect=8), trust_env=False) as http:
        client = GmailClient(
            http,
            account.config,
            account.tokens,
            on_refresh=lambda tokens: store.replace_download_credentials(
                state.oauth_ciphertext,
                GmailAccount(account.email, account.config, tokens),
            ),
        )
        hits = client.get(
            "messages",
            params={
                "q": f"in:sent to:{account.email} subject:{marker}",
                "maxResults": 10,
            },
        )
        for candidate in hits.get("messages", []):
            mail = client.get(
                f"messages/{identifier(candidate.get('id'))}",
                params=[
                    ("format", "metadata"),
                    ("metadataHeaders", "Subject"),
                    ("metadataHeaders", "X-SmartNotify-Reminder"),
                ],
            )
            headers = {
                entry["name"].casefold(): entry["value"]
                for entry in mail.get("payload", {}).get("headers", [])
            }
            if (
                "SENT" in mail.get("labelIds", [])
                and headers.get("x-smartnotify-reminder") == "1"
                and headers.get("subject") == f"SmartNotify · activation cloud {marker}"
            ):
                set_mobile_delivery(db, owner, False)
                confirm_cloud_active(db, owner, source, sync_channel_ready=False)
                setup["verified"] = True
                state_path.write_text(json.dumps(setup), encoding="utf-8")
                print(
                    "Activation Apps Script vérifiée. L’envoi mobile du PC est mis en pause et le cloud devient autorité."
                )
                return True
    print("Google n’a pas encore envoyé la confirmation d’activation.")
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", default="smartnotify")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--verify", action="store_true")
    modes.add_argument("--watch-activation", action="store_true")
    args = parser.parse_args()
    db = None
    try:
        db = open_history()
        if db is None:
            raise ValueError("Coffre SmartNotify indisponible.")
        with db.sessions() as session:
            owner = session.scalar(select(User.id).where(User.username == args.owner))
        if owner is None:
            raise ValueError("Ce compte SmartNotify est introuvable.")
        connected = [
            (source, state)
            for source, state in gmail_sources(db, owner)
            if source.enabled and state.oauth_ciphertext
        ]
        if len(connected) != 1:
            raise ValueError("Le compte Gmail à transférer doit être identifié.")
        source, state = connected[0]
        account = GmailAccount.unseal(db, state.oauth_ciphertext)
        folder = db.path.parent / "gmail-reminders-cloud"
        marker = folder / "state.json"
        if args.verify:
            return 0 if verify(db, owner, source.id, state, account, marker) else 2
        if args.watch_activation:
            end = monotonic() + 1800
            while monotonic() < end:
                if verify(db, owner, source.id, state, account, marker):
                    return 0
                sleep(30)
            return 2
        prepare(db, owner, source.id, account, folder, marker)
        return 0
    except (ValueError, GmailError) as error:
        print(str(error), file=sys.stderr)
        return 1
    finally:
        if db is not None:
            db.engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
