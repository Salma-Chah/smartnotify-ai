"""Security hardening: production guard, TOTP MFA + recovery codes, retention, export & purge."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import struct
from datetime import datetime, timedelta
from secrets import token_bytes, token_hex
from time import time

from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, or_, select, update
from sqlalchemy.dialects.sqlite import insert

from app.db import HistoryDatabase
from app.demo_data import DEMO_PASSWORD
from app.history import Conflict, HistoryRepository
from app.history_auth import PASSWORDS
from app.models import (
    Attachment,
    AttachmentExtraction,
    AuditEvent,
    AuthSession,
    ConnectedSource,
    DraftResponse,
    Feedback,
    GmailSyncState,
    Message,
    Preference,
    ProcessingJob,
    Reminder,
    ReminderSyncOutbox,
    SendRequest,
    Task,
    TelegramBinding,
    User,
    VipCompany,
    VipContact,
    VoiceRecording,
    utcnow,
)

PREF_MFA = "security.mfa_totp"
PREF_RETENTION = "privacy.retention"
PURGE_PHRASE = "SUPPRIMER MES DONNEES"


def enforce_production_guard(*, demo: bool = False) -> None:
    """Block unsafe defaults when SMARTNOTIFY_ENV=production."""
    if os.getenv("SMARTNOTIFY_ENV", "").strip().lower() != "production":
        return
    if demo:
        raise RuntimeError("Le mode démo est strictement interdit en production.")
    if not os.getenv("SMARTNOTIFY_DATA_KEYS", "").strip():
        raise RuntimeError("SMARTNOTIFY_DATA_KEYS est obligatoire en production.")
    api_key = os.getenv("SMARTNOTIFY_API_KEY", "").strip()
    if len(api_key) < 24 or api_key == DEMO_PASSWORD:
        raise RuntimeError("SMARTNOTIFY_API_KEY faible ou absent en production.")


def _totp_at(secret_b32: str, counter: int) -> str:
    key = base64.b32decode(secret_b32.upper(), casefold=True)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return f"{code:06d}"


def verify_totp_step(
    secret_b32: str, code: str, *, now_ts: int | None = None
) -> int | None:
    """Return the matched 30s time-step if code is valid, else None."""
    clean = code.strip()
    if len(clean) != 6 or not clean.isdigit():
        return None
    base_step = int((now_ts if now_ts is not None else time()) // 30)
    for delta in (-1, 0, 1):
        step = base_step + delta
        if hmac.compare_digest(_totp_at(secret_b32, step), clean):
            return step
    return None


def verify_totp_code(secret_b32: str, code: str, *, now_ts: int | None = None) -> bool:
    return verify_totp_step(secret_b32, code, now_ts=now_ts) is not None


def verify_mfa_challenge(
    db: HistoryDatabase,
    user_id: str,
    code: str | None,
    *,
    now_ts: int | None = None,
) -> bool:
    """Enforce MFA at login when enabled, with TOTP replay protection and single-use recovery codes."""
    data = _read_pref(db, user_id, PREF_MFA)
    if not data or not data.get("enabled"):
        return True
    if not code or not code.strip():
        return False
    clean = code.strip()
    matched_step = verify_totp_step(data["secret"], clean, now_ts=now_ts)
    last_step = int(data.get("last_used_step") or -1)
    if matched_step is not None:
        if matched_step <= last_step:
            return False
        data["last_used_step"] = matched_step
        data["updated_at"] = utcnow().isoformat()
        with db.sessions.begin() as session:
            _write_pref(session, db, user_id, PREF_MFA, data)
            session.add(AuditEvent(user_id=user_id, action="security.mfa_verified"))
        return True

    rec_hash = hashlib.sha256(clean.encode("utf-8")).hexdigest()
    hashes = list(data.get("recovery_hashes", []))
    if rec_hash in hashes:
        hashes.remove(rec_hash)
        data["recovery_hashes"] = hashes
        data["updated_at"] = utcnow().isoformat()
        with db.sessions.begin() as session:
            _write_pref(session, db, user_id, PREF_MFA, data)
            session.add(AuditEvent(user_id=user_id, action="security.mfa_recovery_used"))
        return True
    return False


def _read_pref(db: HistoryDatabase, user_id: str, key: str) -> dict | None:
    with db.sessions() as session:
        row = session.scalar(
            select(Preference).where(
                Preference.user_id == user_id, Preference.key == key
            )
        )
        return json.loads(db.decrypt(row.value_ciphertext)) if row else None


def _write_pref(session, db: HistoryDatabase, user_id: str, key: str, value: dict) -> None:
    cipher = db.encrypt(json.dumps(value, ensure_ascii=True))
    stmt = insert(Preference).values(
        user_id=user_id, key=key, value_ciphertext=cipher
    )
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=[Preference.user_id, Preference.key],
            set_={"value_ciphertext": cipher},
        )
    )


def enroll_totp(repo: HistoryRepository, username: str) -> dict:
    """Create a pending TOTP secret + 6 hashed recovery codes (encrypted at rest)."""
    secret = base64.b32encode(token_bytes(20)).decode("ascii").rstrip("=")
    recovery_plain = [f"{token_hex(4)}-{token_hex(4)}" for _ in range(6)]
    recovery_hashes = [
        hashlib.sha256(code.encode("utf-8")).hexdigest() for code in recovery_plain
    ]
    payload = {
        "secret": secret,
        "enabled": False,
        "recovery_hashes": recovery_hashes,
        "updated_at": utcnow().isoformat(),
    }
    with repo.db.sessions.begin() as session:
        _write_pref(session, repo.db, repo.user_id, PREF_MFA, payload)
        repo.audit(session, "security.mfa_enrolled")
    uri = f"otpauth://totp/SmartNotifyAI:{username}?secret={secret}&issuer=SmartNotifyAI"
    return {"otpauth_uri": uri, "secret": secret, "recovery_codes": recovery_plain}


def activate_totp(repo: HistoryRepository, code: str) -> dict:
    data = _read_pref(repo.db, repo.user_id, PREF_MFA)
    if not data or not verify_totp_code(data["secret"], code):
        raise Conflict("Code TOTP invalide.")
    data["enabled"] = True
    data["updated_at"] = utcnow().isoformat()
    with repo.db.sessions.begin() as session:
        _write_pref(session, repo.db, repo.user_id, PREF_MFA, data)
        repo.audit(session, "security.mfa_enabled")
    return {"mfa_enabled": True}


def disable_totp(repo: HistoryRepository, code_or_recovery: str) -> dict:
    data = _read_pref(repo.db, repo.user_id, PREF_MFA)
    if not data or not data.get("enabled"):
        raise Conflict("MFA non activé.")
    valid_totp = verify_totp_code(data["secret"], code_or_recovery)
    rec_hash = hashlib.sha256(code_or_recovery.strip().encode("utf-8")).hexdigest()
    valid_recovery = rec_hash in data.get("recovery_hashes", [])
    if not (valid_totp or valid_recovery):
        raise Conflict("Code TOTP ou code de secours invalide.")
    with repo.db.sessions.begin() as session:
        session.execute(
            delete(Preference).where(
                Preference.user_id == repo.user_id, Preference.key == PREF_MFA
            )
        )
        repo.audit(session, "security.mfa_disabled")
    return {"mfa_enabled": False}


def get_retention_policy(db: HistoryDatabase, user_id: str) -> dict:
    data = _read_pref(db, user_id, PREF_RETENTION)
    return data or {"raw_days": 30, "normalized_days": 90, "attachment_days": 30}


def set_retention_policy(
    repo: HistoryRepository,
    *,
    raw_days: int,
    normalized_days: int,
    attachment_days: int,
) -> dict:
    policy = {
        "raw_days": raw_days,
        "normalized_days": normalized_days,
        "attachment_days": attachment_days,
        "updated_at": utcnow().isoformat(),
    }
    with repo.db.sessions.begin() as session:
        _write_pref(session, repo.db, repo.user_id, PREF_RETENTION, policy)
        repo.audit(session, "privacy.retention_updated")
    return policy


def enforce_retention(
    db: HistoryDatabase,
    user_id: str,
    *,
    now: datetime | None = None,
) -> dict[str, int]:
    """Enforce owner's configured retention policy on expired attachments, voices, messages, and sessions."""
    policy = get_retention_policy(db, user_id)
    current = now or utcnow()
    att_cutoff = current - timedelta(days=int(policy.get("attachment_days", 30)))
    raw_cutoff = current - timedelta(days=int(policy.get("raw_days", 30)))
    norm_cutoff = current - timedelta(days=int(policy.get("normalized_days", 90)))
    sess_cutoff = current - timedelta(days=7)

    with db.sessions.begin() as session:
        # 1. Clear expired binary attachment blobs & their extractions.
        expired_att_ids = session.scalars(
            select(Attachment.id).where(
                Attachment.user_id == user_id,
                Attachment.created_at < att_cutoff,
                or_(
                    Attachment.blob_ciphertext.is_not(None),
                    select(AttachmentExtraction.id)
                    .where(
                        AttachmentExtraction.attachment_id == Attachment.id,
                        AttachmentExtraction.user_id == user_id,
                    )
                    .exists(),
                ),
            )
        ).all()
        attachments_cleared = 0
        if expired_att_ids:
            session.execute(
                delete(AttachmentExtraction).where(
                    AttachmentExtraction.user_id == user_id,
                    AttachmentExtraction.attachment_id.in_(expired_att_ids),
                )
            )
            session.execute(
                update(Attachment)
                .where(
                    Attachment.user_id == user_id,
                    Attachment.id.in_(expired_att_ids),
                )
                .values(blob_ciphertext=None)
            )
            attachments_cleared = len(expired_att_ids)

        # 2. Delete expired raw voice recordings.
        voices_deleted = (
            session.execute(
                delete(VoiceRecording).where(
                    VoiceRecording.user_id == user_id,
                    VoiceRecording.created_at < raw_cutoff,
                )
            ).rowcount
            or 0
        )

        # 3. Delete expired normalized messages (cascading drafts, classifications, jobs, feedback).
        messages_deleted = (
            session.execute(
                delete(Message).where(
                    Message.user_id == user_id,
                    Message.received_at < norm_cutoff,
                )
            ).rowcount
            or 0
        )

        # 4. Prune old expired/revoked auth sessions.
        sessions_deleted = (
            session.execute(
                delete(AuthSession).where(
                    AuthSession.user_id == user_id,
                    or_(
                        AuthSession.expires_at < sess_cutoff,
                        AuthSession.revoked_at < sess_cutoff,
                    ),
                )
            ).rowcount
            or 0
        )

        total = attachments_cleared + voices_deleted + messages_deleted + sessions_deleted
        if total > 0:
            session.add(
                AuditEvent(
                    user_id=user_id,
                    action="privacy.retention_enforced",
                    created_at=current,
                )
            )

    return {
        "attachments_cleared": int(attachments_cleared),
        "voices_deleted": int(voices_deleted),
        "messages_deleted": int(messages_deleted),
        "sessions_deleted": int(sessions_deleted),
    }


def export_owner_data(repo: HistoryRepository) -> dict:
    """Export owner's private structured data (authenticated, owner-scoped only)."""
    with repo.db.sessions() as session:
        msgs = session.scalars(
            repo.owned(Message).order_by(Message.received_at.desc()).limit(500)
        ).all()
        tasks = session.scalars(repo.owned(Task).limit(500)).all()
        vips = session.scalars(repo.owned(VipContact).limit(200)).all()
        return {
            "exported_at": utcnow().isoformat(),
            "retention": get_retention_policy(repo.db, repo.user_id),
            "messages": [
                {
                    "id": m.id,
                    "kind": m.kind,
                    "priority": m.priority,
                    "content_state": m.content_state,
                    "received_at": m.received_at.isoformat(),
                    "subject": repo.db.decrypt(m.subject_ciphertext)
                    if m.subject_ciphertext
                    else None,
                    "content": repo.db.decrypt(m.content_ciphertext)
                    if m.content_ciphertext
                    else None,
                }
                for m in msgs
            ],
            "tasks": [
                {
                    "id": t.id,
                    "state": t.state,
                    "due_at": t.due_at.isoformat() if t.due_at else None,
                    "title": repo.db.decrypt(t.title_ciphertext),
                }
                for t in tasks
            ],
            "vip_contacts": [repo.db.decrypt(v.name_ciphertext) for v in vips],
        }


def purge_owner_data(
    repo: HistoryRepository, *, password: str, confirm_phrase: str
) -> dict:
    """Explicit confirmed purge of all owner's messages, drafts, reminders, VIPs, ML models, and tokens."""
    if confirm_phrase.strip() != PURGE_PHRASE:
        raise Conflict(f"Saisis exactement « {PURGE_PHRASE} » pour confirmer la suppression.")
    with repo.db.sessions.begin() as session:
        user = session.get(User, repo.user_id)
        if user is None:
            raise Conflict("Mot de passe invalide pour la purge.")
        try:
            PASSWORDS.verify(user.password_hash, password)
        except (InvalidHashError, VerificationError):
            raise Conflict("Mot de passe invalide pour la purge.") from None
        for model in (
            ReminderSyncOutbox,
            SendRequest,
            Reminder,
            Task,
            DraftResponse,
            Feedback,
            ProcessingJob,
            Message,
            VipContact,
            VipCompany,
            GmailSyncState,
            TelegramBinding,
            Preference,
            AuthSession,
        ):
            session.execute(delete(model).where(model.user_id == repo.user_id))
        session.execute(
            delete(ConnectedSource).where(
                ConnectedSource.user_id == repo.user_id,
                ConnectedSource.kind != "manual",
            )
        )
        session.add(
            AuditEvent(
                user_id=repo.user_id,
                action="privacy.data_purged",
                created_at=utcnow(),
            )
        )
    return {"purged": True}
