"""Authority state machine, stable IDs, preferences, and persistent outbox for Gmail cloud reminders."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol

import httpx
from sqlalchemy import select, update
from sqlalchemy.dialects.sqlite import insert

from app.db import HistoryDatabase
from app.history import Conflict, HistoryRepository
from app.models import (
    ConnectedSource,
    Message,
    Preference,
    Reminder,
    ReminderSyncOutbox,
    Task,
    utcnow,
)
from app.reminder_dates import ReminderOffsets

AUTHORITY_PREF = "gmail.reminder_authority"
OFFSETS_PREF = "gmail.reminder_offsets"
MOBILE_PREF = "gmail.mobile_reminders"

AuthorityMode = Literal[
    "local",
    "handover_to_cloud",
    "cloud",
    "handover_to_local",
    "suspended",
]


class SyncTemporaryError(RuntimeError):
    """Uncertain or transient transport failure (timeout, network loss)."""


class SyncPermanentError(RuntimeError):
    """Permanent transport rejection (auth revoked, invalid target)."""


@dataclass(frozen=True)
class AuthorityState:
    authority: AuthorityMode = "local"
    source_id: str | None = None
    sync_channel_ready: bool = False
    reason: str | None = None
    updated_at: str | None = None


@dataclass(frozen=True)
class MutationAck:
    stable_id: str
    version: int
    status: str
    applied: bool
    reason: str | None = None


class CloudSyncTransport(Protocol):
    def push_mutation(
        self, owner: str, source_id: str, payload: dict
    ) -> MutationAck: ...


def stable_reminder_id(
    owner: str,
    source_id: str,
    remote_message_id: str,
    kind: str,
    occurrence: int = 1,
) -> str:
    """Deterministic reminder identifier independent of email subject text."""
    raw = f"{owner}|{source_id}|{remote_message_id}|{kind}|{occurrence}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def build_delivery_key(stable_id: str, version: int) -> str:
    """Monotonic idempotency key for a specific reminder version."""
    return f"{stable_id}:v{version}"


def _read_pref_json(db: HistoryDatabase, owner: str, key: str) -> dict | None:
    with db.sessions() as session:
        row = session.scalar(
            select(Preference).where(
                Preference.user_id == owner, Preference.key == key
            )
        )
        if row is None:
            return None
        return json.loads(db.decrypt(row.value_ciphertext))


def _write_pref_json(
    session, db: HistoryDatabase, owner: str, key: str, value: dict
) -> None:
    cipher = db.encrypt(json.dumps(value, ensure_ascii=True))
    stmt = insert(Preference).values(
        user_id=owner, key=key, value_ciphertext=cipher
    )
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=[Preference.user_id, Preference.key],
            set_={"value_ciphertext": cipher},
        )
    )


def get_authority(db: HistoryDatabase, owner: str) -> AuthorityState:
    data = _read_pref_json(db, owner, AUTHORITY_PREF)
    if not data:
        return AuthorityState()
    return AuthorityState(
        authority=data.get("authority", "local"),
        source_id=data.get("source_id"),
        sync_channel_ready=bool(data.get("sync_channel_ready", False)),
        reason=data.get("reason"),
        updated_at=data.get("updated_at"),
    )


def get_authority_in(session, db: HistoryDatabase, owner: str) -> AuthorityState:
    row = session.scalar(
        select(Preference).where(
            Preference.user_id == owner, Preference.key == AUTHORITY_PREF
        )
    )
    if row is None:
        return AuthorityState()
    data = json.loads(db.decrypt(row.value_ciphertext))
    return AuthorityState(
        authority=data.get("authority", "local"),
        source_id=data.get("source_id"),
        sync_channel_ready=bool(data.get("sync_channel_ready", False)),
        reason=data.get("reason"),
        updated_at=data.get("updated_at"),
    )


def _disable_local_mobile_in(session, owner: str) -> None:
    from sqlalchemy import delete

    session.execute(
        delete(Preference).where(
            Preference.user_id == owner, Preference.key == MOBILE_PREF
        )
    )


def begin_handover_to_cloud(
    db: HistoryDatabase,
    owner: str,
    source_id: str,
    *,
    sync_channel_ready: bool = False,
) -> AuthorityState:
    """Start local -> cloud handover: immediately suspend local delivery so zero overlap occurs."""
    now = utcnow()
    with db.sessions.begin() as session:
        _disable_local_mobile_in(session, owner)
        payload = {
            "authority": "handover_to_cloud",
            "source_id": source_id,
            "sync_channel_ready": sync_channel_ready,
            "reason": "En attente de confirmation d’activation cloud.",
            "updated_at": now.isoformat(),
        }
        _write_pref_json(session, db, owner, AUTHORITY_PREF, payload)
        HistoryRepository(db, owner).audit(
            session, "gmail.reminder_authority_handover_cloud", source_id
        )
    return get_authority(db, owner)


def confirm_cloud_active(
    db: HistoryDatabase,
    owner: str,
    source_id: str,
    *,
    sync_channel_ready: bool = False,
) -> AuthorityState:
    """Confirm cloud authority after verified activation ACK. Local delivery remains disabled."""
    now = utcnow()
    with db.sessions.begin() as session:
        current = get_authority_in(session, db, owner)
        if current.authority not in {"handover_to_cloud", "cloud", "local"}:
            raise Conflict(
                f"Transition vers cloud impossible depuis l’état {current.authority}."
            )
        _disable_local_mobile_in(session, owner)
        payload = {
            "authority": "cloud",
            "source_id": source_id,
            "sync_channel_ready": sync_channel_ready,
            "reason": None,
            "updated_at": now.isoformat(),
        }
        _write_pref_json(session, db, owner, AUTHORITY_PREF, payload)
        HistoryRepository(db, owner).audit(
            session, "gmail.reminder_authority_cloud_active", source_id
        )
    return get_authority(db, owner)


def begin_handover_to_local(
    db: HistoryDatabase, owner: str, source_id: str | None = None
) -> AuthorityState:
    """Start cloud -> local return. Local delivery stays disabled until cloud pause is ACKed."""
    now = utcnow()
    with db.sessions.begin() as session:
        current = get_authority_in(session, db, owner)
        _disable_local_mobile_in(session, owner)
        payload = {
            "authority": "handover_to_local",
            "source_id": source_id or current.source_id,
            "sync_channel_ready": False,
            "reason": "En attente de confirmation de pause du déclencheur cloud.",
            "updated_at": now.isoformat(),
        }
        _write_pref_json(session, db, owner, AUTHORITY_PREF, payload)
        HistoryRepository(db, owner).audit(
            session, "gmail.reminder_authority_handover_local"
        )
    return get_authority(db, owner)


def confirm_local_active(db: HistoryDatabase, owner: str) -> AuthorityState:
    """Confirm local authority after cloud trigger pause is verified."""
    now = utcnow()
    with db.sessions.begin() as session:
        current = get_authority_in(session, db, owner)
        if current.authority not in {"handover_to_local", "suspended", "local"}:
            raise Conflict(
                "Mets d’abord le déclencheur cloud en pause avant de réactiver le local."
            )
        payload = {
            "authority": "local",
            "source_id": current.source_id,
            "sync_channel_ready": False,
            "reason": None,
            "updated_at": now.isoformat(),
        }
        _write_pref_json(session, db, owner, AUTHORITY_PREF, payload)
        HistoryRepository(db, owner).audit(
            session, "gmail.reminder_authority_local_active"
        )
    return get_authority(db, owner)


def suspend_authority(
    db: HistoryDatabase, owner: str, reason: str
) -> AuthorityState:
    """Suspend both deliverers when handover or sync outcome is uncertain."""
    now = utcnow()
    with db.sessions.begin() as session:
        current = get_authority_in(session, db, owner)
        _disable_local_mobile_in(session, owner)
        payload = {
            "authority": "suspended",
            "source_id": current.source_id,
            "sync_channel_ready": False,
            "reason": reason[:180],
            "updated_at": now.isoformat(),
        }
        _write_pref_json(session, db, owner, AUTHORITY_PREF, payload)
        HistoryRepository(db, owner).audit(
            session, "gmail.reminder_authority_suspended"
        )
    return get_authority(db, owner)


def get_reminder_offsets(db: HistoryDatabase, owner: str) -> ReminderOffsets:
    data = _read_pref_json(db, owner, OFFSETS_PREF)
    if not data:
        return ReminderOffsets()
    return ReminderOffsets(
        meeting_minutes=int(data.get("meeting_minutes", 30)),
        deadline_hours=int(data.get("deadline_hours", 24)),
        date_only_hour=int(data.get("date_only_hour", 9)),
        date_only_minute=int(data.get("date_only_minute", 0)),
    )


def get_reminder_offsets_in(
    session, db: HistoryDatabase, owner: str
) -> ReminderOffsets:
    row = session.scalar(
        select(Preference).where(
            Preference.user_id == owner, Preference.key == OFFSETS_PREF
        )
    )
    if row is None:
        return ReminderOffsets()
    data = json.loads(db.decrypt(row.value_ciphertext))
    return ReminderOffsets(
        meeting_minutes=int(data.get("meeting_minutes", 30)),
        deadline_hours=int(data.get("deadline_hours", 24)),
        date_only_hour=int(data.get("date_only_hour", 9)),
        date_only_minute=int(data.get("date_only_minute", 0)),
    )


def set_reminder_offsets(
    db: HistoryDatabase, owner: str, offsets: ReminderOffsets
) -> ReminderOffsets:
    payload = {
        "meeting_minutes": offsets.meeting_minutes,
        "deadline_hours": offsets.deadline_hours,
        "date_only_hour": offsets.date_only_hour,
        "date_only_minute": offsets.date_only_minute,
    }
    with db.sessions.begin() as session:
        _write_pref_json(session, db, owner, OFFSETS_PREF, payload)
        HistoryRepository(db, owner).audit(session, "gmail.reminder_offsets_updated")
    return offsets


def enqueue_sync_mutation(
    session,
    db: HistoryDatabase,
    owner: str,
    *,
    task: Task,
    reminder: Reminder | None,
    operation: Literal["upsert", "cancel", "dismiss"],
    now: datetime,
) -> ReminderSyncOutbox | None:
    """Create a versioned outbox record (including tombstones) for cloud reconciliation."""
    msg = session.scalar(
        select(Message).where(Message.id == task.message_id, Message.user_id == owner)
    )
    if msg is None or task.detected_kind is None:
        return None
    sid = (
        reminder.stable_id
        if reminder and reminder.stable_id
        else stable_reminder_id(
            owner, msg.source_id, msg.remote_id, task.detected_kind
        )
    )
    version = reminder.version if reminder is not None else 1
    delivery_key = (
        reminder.delivery_key
        if reminder and reminder.delivery_key
        else build_delivery_key(sid, version)
    )
    if reminder is not None:
        reminder.stable_id = sid
        reminder.delivery_key = delivery_key
        reminder.sync_state = "pending_sync"
        reminder.sync_updated_at = now

    # Supersede older unsent/failed/unknown outbox items for this stable_id.
    session.execute(
        update(ReminderSyncOutbox)
        .where(
            ReminderSyncOutbox.user_id == owner,
            ReminderSyncOutbox.stable_id == sid,
            ReminderSyncOutbox.version < version,
            ReminderSyncOutbox.state.in_(("pending", "failed", "unknown")),
        )
        .values(state="superseded", updated_at=now)
    )

    payload = {
        "stableId": sid,
        "id": msg.remote_id,
        "sourceId": msg.source_id,
        "kind": task.detected_kind,
        "occurrence": 1,
        "version": version,
        "operation": operation,
        "tombstone": operation == "cancel",
        "due": int(task.due_at.timestamp() * 1000) if task.due_at else None,
        "fire": int(reminder.fire_at.timestamp() * 1000) if reminder else None,
        "dayOnly": bool(task.date_only),
        "deliveryKey": delivery_key,
        "at": int(now.timestamp() * 1000),
    }
    entry = ReminderSyncOutbox(
        user_id=owner,
        task_id=task.id,
        reminder_id=reminder.id if reminder else None,
        stable_id=sid,
        version=version,
        operation=operation,
        payload_ciphertext=db.encrypt(json.dumps(payload, ensure_ascii=True)),
        state="pending",
        attempts=0,
        next_retry_at=now,
        updated_at=now,
    )
    session.add(entry)
    return entry


def reconcile_outbox(
    db: HistoryDatabase,
    owner: str,
    transport: CloudSyncTransport,
    *,
    now_fn: Callable[[], datetime] = utcnow,
    max_attempts: int = 5,
) -> Counter:
    """Push pending/retryable outbox mutations and mark reminders synced ONLY on explicit ACK."""
    totals: Counter = Counter()
    now = now_fn()
    repo = HistoryRepository(db, owner)

    with db.sessions() as session:
        entries = session.scalars(
            select(ReminderSyncOutbox)
            .where(
                ReminderSyncOutbox.user_id == owner,
                ReminderSyncOutbox.state.in_(("pending", "failed", "unknown")),
                ReminderSyncOutbox.attempts < max_attempts,
                (
                    ReminderSyncOutbox.next_retry_at.is_(None)
                    | (ReminderSyncOutbox.next_retry_at <= now)
                ),
            )
            .order_by(ReminderSyncOutbox.stable_id, ReminderSyncOutbox.version)
            .limit(50)
        ).all()

    for entry in entries:
        payload = json.loads(db.decrypt(entry.payload_ciphertext))
        source_id = payload.get("sourceId", "")
        with db.sessions.begin() as session:
            claimed = session.scalar(
                update(ReminderSyncOutbox)
                .where(
                    ReminderSyncOutbox.id == entry.id,
                    ReminderSyncOutbox.user_id == owner,
                    ReminderSyncOutbox.state.in_(("pending", "failed", "unknown")),
                    select(ConnectedSource.id)
                    .where(
                        ConnectedSource.id == source_id,
                        ConnectedSource.user_id == owner,
                        ConnectedSource.enabled.is_(True),
                    )
                    .exists(),
                )
                .values(
                    state="in_flight",
                    attempts=ReminderSyncOutbox.attempts + 1,
                    updated_at=now,
                )
                .returning(ReminderSyncOutbox.attempts)
            )
        if claimed is None:
            continue

        try:
            ack = transport.push_mutation(owner, source_id, payload)
        except SyncTemporaryError as error:
            backoff = timedelta(minutes=min(30, 2 ** min(claimed, 5)))
            with db.sessions.begin() as session:
                session.execute(
                    update(ReminderSyncOutbox)
                    .where(
                        ReminderSyncOutbox.id == entry.id,
                        ReminderSyncOutbox.state == "in_flight",
                    )
                    .values(
                        state="unknown",
                        next_retry_at=now + backoff,
                        last_error=str(error)[:200],
                        updated_at=now,
                    )
                )
                if entry.reminder_id:
                    session.execute(
                        update(Reminder)
                        .where(
                            Reminder.id == entry.reminder_id,
                            Reminder.user_id == owner,
                            Reminder.version == entry.version,
                        )
                        .values(sync_state="sync_unknown", sync_updated_at=now)
                    )
                repo.audit(session, "gmail.reminder_sync_unknown", entry.task_id)
            totals["unknown"] += 1
            continue
        except SyncPermanentError as error:
            with db.sessions.begin() as session:
                session.execute(
                    update(ReminderSyncOutbox)
                    .where(
                        ReminderSyncOutbox.id == entry.id,
                        ReminderSyncOutbox.state == "in_flight",
                    )
                    .values(
                        state="failed",
                        attempts=max_attempts,
                        last_error=str(error)[:200],
                        updated_at=now,
                    )
                )
                if entry.reminder_id:
                    session.execute(
                        update(Reminder)
                        .where(
                            Reminder.id == entry.reminder_id,
                            Reminder.user_id == owner,
                            Reminder.version == entry.version,
                        )
                        .values(sync_state="sync_failed", sync_updated_at=now)
                    )
                repo.audit(session, "gmail.reminder_sync_failed", entry.task_id)
            totals["failed"] += 1
            continue

        # Verify ACK matches exact stable_id and version (or higher acknowledged version).
        if ack.stable_id != entry.stable_id or ack.version < entry.version:
            with db.sessions.begin() as session:
                session.execute(
                    update(ReminderSyncOutbox)
                    .where(
                        ReminderSyncOutbox.id == entry.id,
                        ReminderSyncOutbox.state == "in_flight",
                    )
                    .values(
                        state="unknown",
                        next_retry_at=now + timedelta(minutes=2),
                        last_error="Accusé de réception incohérent.",
                        updated_at=now,
                    )
                )
                if entry.reminder_id:
                    session.execute(
                        update(Reminder)
                        .where(
                            Reminder.id == entry.reminder_id,
                            Reminder.user_id == owner,
                            Reminder.version == entry.version,
                        )
                        .values(sync_state="sync_unknown", sync_updated_at=now)
                    )
            totals["unknown"] += 1
            continue

        with db.sessions.begin() as session:
            session.execute(
                update(ReminderSyncOutbox)
                .where(
                    ReminderSyncOutbox.id == entry.id,
                    ReminderSyncOutbox.state == "in_flight",
                )
                .values(
                    state="acked",
                    acked_at=now,
                    last_error=ack.reason[:200] if ack.reason else None,
                    updated_at=now,
                )
            )
            if entry.reminder_id:
                rem = session.scalar(
                    select(Reminder).where(
                        Reminder.id == entry.reminder_id, Reminder.user_id == owner
                    )
                )
                if rem is not None:
                    # Never erase an already-delivered cloud status.
                    if rem.cloud_state != "sent":
                        rem.cloud_state = ack.status
                    if ack.status == "sent":
                        rem.cloud_state = "sent"
                    rem.synced_version = max(rem.synced_version, entry.version)
                    if rem.version == entry.version:
                        rem.sync_state = "synced"
                    rem.sync_updated_at = now
            if entry.operation == "cancel" and ack.status == "sent":
                repo.audit(
                    session, "gmail.reminder_cancel_after_delivery", entry.task_id
                )
                totals["already_delivered"] += 1
            else:
                repo.audit(session, "gmail.reminder_sync_acked", entry.task_id)
                totals["acked"] += 1
    return totals


class HttpCloudSyncTransport:
    """Authenticated HTTPS transport for cloud reminder mutations (disabled by default)."""

    def __init__(
        self,
        *,
        endpoint_url: str,
        bearer_token: str,
        http: httpx.Client | None = None,
    ) -> None:
        from urllib.parse import urlsplit

        parsed = urlsplit(endpoint_url.strip())
        if parsed.scheme != "https" or not parsed.hostname or parsed.fragment:
            raise ValueError("SMARTNOTIFY_CLOUD_SYNC_URL doit être une URL HTTPS valide.")
        if parsed.hostname.casefold() in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Adresse locale refusée pour la synchronisation cloud.")
        if len(bearer_token.strip()) < 16:
            raise ValueError("Jeton de synchronisation cloud trop court.")
        self.endpoint_url = endpoint_url.strip()
        self.bearer_token = bearer_token.strip()
        self._http = http

    @classmethod
    def from_env(cls) -> HttpCloudSyncTransport | None:
        import os

        url = os.getenv("SMARTNOTIFY_CLOUD_SYNC_URL", "").strip()
        token = os.getenv("SMARTNOTIFY_CLOUD_SYNC_TOKEN", "").strip()
        if not (url and token):
            return None
        return cls(endpoint_url=url, bearer_token=token)

    def push_mutation(
        self, owner: str, source_id: str, payload: dict
    ) -> MutationAck:

        headers = {
            "Authorization": f"Bearer {self.bearer_token}",
            "Content-Type": "application/json",
            "X-SmartNotify-Delivery-Key": str(payload.get("delivery_key", "")),
        }
        body = {"owner": owner, "source_id": source_id, "mutation": payload}
        try:
            if self._http is not None:
                resp = self._http.post(
                    self.endpoint_url, json=body, headers=headers, follow_redirects=False
                )
            else:
                with httpx.Client(
                    timeout=httpx.Timeout(15, connect=5),
                    trust_env=False,
                    follow_redirects=False,
                ) as client:
                    resp = client.post(
                        self.endpoint_url, json=body, headers=headers, follow_redirects=False
                    )
        except httpx.HTTPError as exc:
            raise SyncTemporaryError(f"Erreur réseau cloud sync : {exc}") from None
        if resp.status_code in {400, 401, 403, 404, 422}:
            raise SyncPermanentError(f"Mutation refusée par le cloud ({resp.status_code}).")
        if not resp.is_success:
            raise SyncTemporaryError(f"Service cloud temporairement indisponible ({resp.status_code}).")
        try:
            data = resp.json()
            return MutationAck(
                stable_id=str(data["stable_id"]),
                version=int(data["version"]),
                status=str(data.get("status", "acked")),
                applied=bool(data.get("applied", True)),
                reason=data.get("reason"),
            )
        except (ValueError, KeyError, TypeError):
            raise SyncTemporaryError("Réponse ACK cloud illisible.") from None


class SimulatedCloudTransport:
    """In-memory simulated cloud transport for deterministic tests (default non-live adapter)."""

    def __init__(self) -> None:
        self.records: dict[str, dict] = {}
        self.fault: Literal[
            "none", "timeout_before_ack", "timeout_after_ack", "permanent"
        ] = "none"
        self.calls: list[dict] = []

    def push_mutation(
        self, owner: str, source_id: str, payload: dict
    ) -> MutationAck:
        self.calls.append({"owner": owner, "source_id": source_id, "payload": payload})
        if self.fault == "permanent":
            raise SyncPermanentError("Autorisation cloud révoquée (simulation).")
        if self.fault == "timeout_before_ack":
            raise SyncTemporaryError("Timeout avant réception cloud (simulation).")

        sid = payload["stableId"]
        version = int(payload["version"])
        op = payload["operation"]
        existing = self.records.get(sid)

        if existing is not None:
            if existing["status"] == "sent":
                ack = MutationAck(
                    stable_id=sid,
                    version=max(existing["version"], version),
                    status="sent",
                    applied=False,
                    reason="already_delivered",
                )
            elif existing["status"] in {"sending", "unknown"}:
                ack = MutationAck(
                    stable_id=sid,
                    version=existing["version"],
                    status=existing["status"],
                    applied=False,
                    reason="delivery_in_progress_or_unknown",
                )
            elif version < existing["version"]:
                ack = MutationAck(
                    stable_id=sid,
                    version=existing["version"],
                    status=existing["status"],
                    applied=False,
                    reason="stale_version",
                )
            elif version == existing["version"]:
                ack = MutationAck(
                    stable_id=sid,
                    version=existing["version"],
                    status=existing["status"],
                    applied=True,
                    reason="idempotent_replay",
                )
            else:
                new_status = (
                    "cancelled"
                    if op == "cancel"
                    else "dismissed"
                    if op == "dismiss"
                    else "scheduled"
                )
                self.records[sid] = {
                    **existing,
                    **payload,
                    "status": new_status,
                    "version": version,
                }
                ack = MutationAck(
                    stable_id=sid,
                    version=version,
                    status=new_status,
                    applied=True,
                )
        else:
            new_status = (
                "cancelled"
                if op == "cancel"
                else "dismissed"
                if op == "dismiss"
                else "scheduled"
            )
            self.records[sid] = {**payload, "status": new_status, "version": version}
            ack = MutationAck(
                stable_id=sid, version=version, status=new_status, applied=True
            )

        if self.fault == "timeout_after_ack":
            raise SyncTemporaryError("Timeout après application cloud (simulation).")
        return ack
