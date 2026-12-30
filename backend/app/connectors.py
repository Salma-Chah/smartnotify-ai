"""Unified inbound connector contract, capabilities, status, and safe lifecycle controls."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from sqlalchemy import func, select, update
from sqlalchemy.dialects.sqlite import insert

from app.db import HistoryDatabase
from app.history import Conflict, HistoryRepository
from app.jobs import requeue_on_content_change
from app.models import (
    ConnectedSource,
    GmailSyncState,
    Message,
    Preference,
    ProcessingJob,
    TelegramBinding,
    utcnow,
)

SourceKind = Literal[
    "gmail",
    "telegram",
    "whatsapp_business",
    "linkedin_notification",
    "manual",
]
ConnectorHealth = Literal[
    "connected",
    "paused",
    "auth_required",
    "degraded",
    "unpaired",
]


@dataclass(frozen=True)
class NormalizedMedia:
    media_type: str
    filename: str | None = None
    size_bytes: int = 0
    remote_ref: str | None = None
    extractable: bool = True


@dataclass(frozen=True)
class InboundEnvelope:
    """Common internal ingestion contract shared across all authorized connectors."""

    source_kind: SourceKind
    source_id: str
    account_ref: str
    remote_id: str
    received_at: datetime
    kind: Literal["text", "voice", "notification"]
    content_state: Literal["content_available", "partial", "missing"]
    conversation_ref: str | None = None
    sender: str | None = None
    subject: str | None = None
    text: str | None = None
    media: tuple[NormalizedMedia, ...] = ()
    origin_url: str | None = None
    consent_scope: str = "read_only"
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class ConnectorCapabilities:
    source_kind: SourceKind
    collects: tuple[str, ...]
    can_sync: bool
    can_receive_media: bool
    can_send_confirmed: bool
    send_mode: Literal["confirmed_api", "copy_only"]
    scopes: tuple[str, ...]
    limits: str


CAPABILITIES: dict[str, ConnectorCapabilities] = {
    "gmail": ConnectorCapabilities(
        source_kind="gmail",
        collects=("text", "attachments", "threads"),
        can_sync=True,
        can_receive_media=True,
        can_send_confirmed=True,
        send_mode="confirmed_api",
        scopes=("gmail.readonly", "gmail.send (séparé sur confirmation)"),
        limits="Envoi uniquement après validation humaine exacte et consentement gmail.send séparé.",
    ),
    "telegram": ConnectorCapabilities(
        source_kind="telegram",
        collects=("voice", "text", "media"),
        can_sync=True,
        can_receive_media=True,
        can_send_confirmed=False,
        send_mode="copy_only",
        scopes=("bot_api:private_paired_chat",),
        limits="Bot dédié associé à une seule conversation privée ; aucun accès aux autres conversations privées.",
    ),
    "whatsapp_business": ConnectorCapabilities(
        source_kind="whatsapp_business",
        collects=("text", "audio", "document", "image"),
        can_sync=True,
        can_receive_media=True,
        can_send_confirmed=False,
        send_mode="copy_only",
        scopes=("meta_cloud_api:webhook_messages",),
        limits="WhatsApp Business Cloud API officielle uniquement ; médias entrants expirés après 7 jours chez Meta.",
    ),
    "linkedin_notification": ConnectorCapabilities(
        source_kind="linkedin_notification",
        collects=("gmail_authenticated_notifications",),
        can_sync=True,
        can_receive_media=False,
        can_send_confirmed=False,
        send_mode="copy_only",
        scopes=("gmail.readonly (notifications DKIM/DMARC LinkedIn)",),
        limits="Uniquement les notifications Gmail authentifiées ; pas de lecture ni d’envoi direct des DM LinkedIn absents.",
    ),
    "manual": ConnectorCapabilities(
        source_kind="manual",
        collects=("text", "voice", "manual_import"),
        can_sync=False,
        can_receive_media=True,
        can_send_confirmed=False,
        send_mode="copy_only",
        scopes=("local_owner",),
        limits="Import volontaire par l’utilisateur (y compris futur partage iPhone).",
    ),
}


@dataclass(frozen=True)
class SourceStatus:
    id: str
    kind: SourceKind
    label: str
    enabled: bool
    status: ConnectorHealth
    last_sync_at: datetime | None
    lag_seconds: int | None
    last_error: str | None
    pending_jobs: int
    failed_jobs: int
    message_count: int
    capabilities: ConnectorCapabilities


def _error_pref_key(source_id: str) -> str:
    return f"connector.error.{source_id}"


def record_source_error(
    db: HistoryDatabase, user_id: str, source_id: str, error_message: str | None
) -> None:
    """Persist or clear a non-sensitive technical error for connector observability."""
    key = _error_pref_key(source_id)
    with db.sessions.begin() as session:
        if error_message is None:
            from sqlalchemy import delete

            session.execute(
                delete(Preference).where(
                    Preference.user_id == user_id, Preference.key == key
                )
            )
            return
        payload = json.dumps(
            {"error": error_message[:200], "at": utcnow().isoformat()},
            ensure_ascii=True,
        )
        cipher = db.encrypt(payload)
        stmt = insert(Preference).values(
            user_id=user_id, key=key, value_ciphertext=cipher
        )
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=[Preference.user_id, Preference.key],
                set_={"value_ciphertext": cipher},
            )
        )


def _read_source_error(
    session, db: HistoryDatabase, user_id: str, source_id: str
) -> str | None:
    row = session.scalar(
        select(Preference).where(
            Preference.user_id == user_id,
            Preference.key == _error_pref_key(source_id),
        )
    )
    if row is None:
        return None
    try:
        data = json.loads(db.decrypt(row.value_ciphertext))
        return str(data.get("error") or "")[:200] or None
    except ValueError:
        return None


def _build_status(
    session, db: HistoryDatabase, user_id: str, source: ConnectedSource, now: datetime
) -> SourceStatus:
    last_sync_at: datetime | None = None
    last_error = _read_source_error(session, db, user_id, source.id)
    health: ConnectorHealth = "connected" if source.enabled else "paused"

    if source.kind == "gmail":
        gs = session.scalar(
            select(GmailSyncState).where(
                GmailSyncState.user_id == user_id,
                GmailSyncState.source_id == source.id,
            )
        )
        if gs is None or gs.oauth_ciphertext is None:
            health = "auth_required"
        else:
            last_sync_at = gs.last_synced_at
            if not source.enabled:
                health = "paused"
    elif source.kind == "telegram":
        tb = session.scalar(
            select(TelegramBinding).where(
                TelegramBinding.user_id == user_id,
                TelegramBinding.source_id == source.id,
            )
        )
        if tb is None or tb.chat_id_ciphertext is None:
            health = "unpaired"
        elif not source.enabled:
            health = "paused"
    elif source.kind == "linkedin_notification":
        gmail_parent = session.scalar(
            select(GmailSyncState)
            .join(ConnectedSource, ConnectedSource.id == GmailSyncState.source_id)
            .where(
                ConnectedSource.user_id == user_id,
                ConnectedSource.kind == "gmail",
                ConnectedSource.account_ref == source.account_ref,
            )
        )
        if gmail_parent is not None:
            last_sync_at = gmail_parent.last_synced_at
            if gmail_parent.oauth_ciphertext is None:
                health = "auth_required"

    msg_stats = session.execute(
        select(func.count(Message.id), func.max(Message.received_at)).where(
            Message.user_id == user_id, Message.source_id == source.id
        )
    ).one()
    message_count = int(msg_stats[0] or 0)
    if last_sync_at is None and msg_stats[1] is not None:
        last_sync_at = msg_stats[1]

    pending_jobs = int(
        session.scalar(
            select(func.count(ProcessingJob.id))
            .join(Message, Message.id == ProcessingJob.message_id)
            .where(
                ProcessingJob.user_id == user_id,
                Message.source_id == source.id,
                ProcessingJob.state.in_(("pending", "running", "retry")),
            )
        )
        or 0
    )
    failed_jobs = int(
        session.scalar(
            select(func.count(ProcessingJob.id))
            .join(Message, Message.id == ProcessingJob.message_id)
            .where(
                ProcessingJob.user_id == user_id,
                Message.source_id == source.id,
                ProcessingJob.state == "failed",
            )
        )
        or 0
    )
    if health == "connected" and (last_error or failed_jobs > 0):
        health = "degraded"

    lag_seconds = (
        max(0, int((now - last_sync_at).total_seconds()))
        if last_sync_at is not None
        else None
    )
    return SourceStatus(
        id=source.id,
        kind=source.kind,
        label=db.decrypt(source.label_ciphertext),
        enabled=source.enabled,
        status=health,
        last_sync_at=last_sync_at,
        lag_seconds=lag_seconds,
        last_error=last_error,
        pending_jobs=pending_jobs,
        failed_jobs=failed_jobs,
        message_count=message_count,
        capabilities=CAPABILITIES[source.kind],
    )


def list_source_statuses(repo: HistoryRepository) -> list[SourceStatus]:
    now = utcnow()
    with repo.db.sessions() as session:
        sources = session.scalars(
            repo.owned(ConnectedSource).order_by(ConnectedSource.created_at)
        ).all()
        return [
            _build_status(session, repo.db, repo.user_id, src, now) for src in sources
        ]


def get_source_status(repo: HistoryRepository, source_id: str) -> SourceStatus:
    now = utcnow()
    with repo.db.sessions() as session:
        src = repo.get(session, ConnectedSource, source_id)
        return _build_status(session, repo.db, repo.user_id, src, now)


def set_source_paused(
    repo: HistoryRepository, source_id: str, *, paused: bool
) -> SourceStatus:
    now = utcnow()
    with repo.db.sessions.begin() as session:
        src = repo.get(session, ConnectedSource, source_id)
        if not paused:
            if src.kind == "gmail":
                gs = session.scalar(
                    select(GmailSyncState).where(
                        GmailSyncState.user_id == repo.user_id,
                        GmailSyncState.source_id == src.id,
                    )
                )
                if gs is None or gs.oauth_ciphertext is None:
                    raise Conflict(
                        "Reconnecte d’abord le compte Gmail avant de réactiver cette source."
                    )
            elif src.kind == "telegram":
                tb = session.scalar(
                    select(TelegramBinding).where(
                        TelegramBinding.user_id == repo.user_id,
                        TelegramBinding.source_id == src.id,
                    )
                )
                if tb is None or tb.chat_id_ciphertext is None:
                    raise Conflict(
                        "Associe d’abord la conversation privée Telegram avec /lier."
                    )
        src.enabled = not paused
        repo.audit(
            session,
            "source.paused" if paused else "source.resumed",
            src.id,
        )
        return _build_status(session, repo.db, repo.user_id, src, now)


def revoke_source(repo: HistoryRepository, source_id: str) -> SourceStatus:
    """Disable source and clear local credentials/pairing without deleting archived history."""
    now = utcnow()
    with repo.db.sessions.begin() as session:
        src = repo.get(session, ConnectedSource, source_id)
        src.enabled = False
        if src.kind == "gmail":
            session.execute(
                update(GmailSyncState)
                .where(
                    GmailSyncState.user_id == repo.user_id,
                    GmailSyncState.source_id == src.id,
                )
                .values(
                    oauth_ciphertext=None,
                    send_oauth_ciphertext=None,
                    lease_token=None,
                    lease_until=None,
                )
            )
            session.execute(
                update(ConnectedSource)
                .where(
                    ConnectedSource.user_id == repo.user_id,
                    ConnectedSource.kind == "linkedin_notification",
                    ConnectedSource.account_ref == src.account_ref,
                )
                .values(enabled=False)
            )
        elif src.kind == "telegram":
            session.execute(
                update(TelegramBinding)
                .where(
                    TelegramBinding.user_id == repo.user_id,
                    TelegramBinding.source_id == src.id,
                )
                .values(chat_id_ciphertext=None)
            )
        repo.audit(session, "source.revoked", src.id)
        return _build_status(session, repo.db, repo.user_id, src, now)


def apply_late_text(
    db: HistoryDatabase,
    user_id: str,
    message_id: str,
    text: str,
    *,
    content_state: Literal["content_available", "partial"] = "content_available",
    language: str | None = None,
) -> bool:
    """Attach late-arriving extracted/transcribed text and requeue classification safely."""
    cleaned = text.strip()
    if not cleaned:
        return False
    repo = HistoryRepository(db, user_id)
    with db.sessions.begin() as session:
        msg = repo.get(session, Message, message_id)
        msg.content_ciphertext = db.encrypt(cleaned)
        msg.content_state = content_state
        if language:
            msg.transcription_language = language
        requeue_on_content_change(
            session, user_id=user_id, message_id=msg.id, kind="classify_message"
        )
        repo.audit(session, "message.content_updated", msg.id)
        return True
