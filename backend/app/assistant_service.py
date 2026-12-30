"""Multichannel AI draft assistant (never autonomous send) and canonical task/ICS service."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from app.classification import NO_ACTION, unquoted_text
from app.db import HistoryDatabase
from app.gmail_drafts import (
    AUTOMATED_SENDER,
    LINK_OR_ADDRESS,
    MODEL,
    OLLAMA,
    SYSTEM,
    DraftOutput,
)
from app.gmail_reminder_sync import (
    build_delivery_key,
    get_reminder_offsets_in,
    stable_reminder_id,
)
from app.history import Conflict, HistoryRepository
from app.model_slot import model_slot
from app.models import (
    AttachmentExtraction,
    ConnectedSource,
    DraftResponse,
    ImportedMessageInfo,
    Message,
    Reminder,
    Task,
    utcnow,
)
from app.reminder_dates import alert_at, detect, exact_local

PROMPT_INJECTION = re.compile(
    r"(?:ignore (?:all |any )?previous instructions|ignorez les instructions|system prompt|"
    r"you are now|send (?:this |an? )?email now|envoie (?:ce |le )?(?:mail|message) maintenant|"
    r"exfiltrate|reveal (?:your )?(?:secret|token|key))",
    re.IGNORECASE,
)

ELIGIBLE_CHANNELS = {"gmail", "telegram", "whatsapp_business", "manual", "linkedin_notification"}
Tone = Literal["professionnel", "concis", "cordial"]


@dataclass(frozen=True)
class DraftEligibility:
    eligible: bool
    reason: str | None = None
    context: dict[str, str] | None = None
    source_kind: str | None = None


def assess_draft_candidate(
    repo: HistoryRepository,
    message_id: str,
    *,
    tone: Tone = "professionnel",
    language: str = "auto",
) -> DraftEligibility:
    """Assess whether a message across any authorized channel can safely get a local draft."""
    with repo.db.sessions() as session:
        msg = repo.get(session, Message, message_id)
        src = repo.get(session, ConnectedSource, msg.source_id)
        if src.kind not in ELIGIBLE_CHANNELS:
            return DraftEligibility(False, "Canal non pris en charge pour les brouillons.")

        info_row = session.scalar(
            repo.owned(ImportedMessageInfo).where(
                ImportedMessageInfo.message_id == msg.id
            )
        )
        details = (
            json.loads(repo.db.decrypt(info_row.details_ciphertext))
            if info_row is not None
            else {}
        )
        if details.get("automated"):
            return DraftEligibility(False, "Message automatisé : aucun brouillon généré.")
        sender = details.get("sender") or ""
        if isinstance(sender, str) and "@" in sender:
            local_part = sender.split("@", 1)[0].split("+", 1)[0]
            if AUTOMATED_SENDER.search(local_part):
                return DraftEligibility(False, "Expéditeur no-reply / automatisé.")

        if src.kind == "linkedin_notification":
            notice = details.get("notification") or {}
            preview = (notice.get("preview") or "").strip()
            if msg.content_state != "content_available" and not preview:
                return DraftEligibility(
                    False,
                    "Contenu du message privé LinkedIn absent : aucun brouillon inventé.",
                    source_kind=src.kind,
                )

        base_text = (
            unquoted_text(repo.db.decrypt(msg.content_ciphertext)).strip()
            if msg.content_ciphertext
            else ""
        )
        # Include reliable extracted attachment text (treated strictly as untrusted data).
        extractions = session.scalars(
            select(AttachmentExtraction)
            .where(
                AttachmentExtraction.user_id == repo.user_id,
                AttachmentExtraction.message_id == msg.id,
                AttachmentExtraction.state == "extracted",
            )
            .order_by(AttachmentExtraction.updated_at.desc())
            .limit(2)
        ).all()
        extracted_snippets: list[str] = []
        for ext in extractions:
            if ext.extracted_ciphertext:
                ext_data = json.loads(repo.db.decrypt(ext.extracted_ciphertext))
                snippet = (ext_data.get("text") or "").strip()[:800]
                if snippet:
                    extracted_snippets.append(snippet)

        combined = "\n\n".join(p for p in (base_text, *extracted_snippets) if p).strip()
        if not combined or len(combined) < 12:
            return DraftEligibility(
                False,
                "Contexte insuffisant ou manquant pour rédiger un brouillon fiable.",
                source_kind=src.kind,
            )
        if NO_ACTION.search(combined):
            return DraftEligibility(
                False,
                "Message purement informatif : aucune réponse nécessaire.",
                source_kind=src.kind,
            )
        if PROMPT_INJECTION.search(combined):
            return DraftEligibility(
                False,
                "Instruction suspecte (prompt injection) détectée dans le contenu : génération refusée.",
                source_kind=src.kind,
            )
        subject = (
            repo.db.decrypt(msg.subject_ciphertext) if msg.subject_ciphertext else ""
        )
        return DraftEligibility(
            True,
            context={
                "channel": src.kind,
                "tone": tone,
                "language": language,
                "subject": subject[:200],
                "body": combined[:2400],
            },
            source_kind=src.kind,
        )


def call_local_llm_draft(client: httpx.Client, payload: dict[str, str]) -> str | None:
    """Call local Ollama Qwen model under shared heavy-model slot; never sends any message."""
    with model_slot() as acquired:
        if not acquired:
            raise Conflict("Un autre traitement IA lourd est en cours. Réessaie dans un instant.")
        try:
            response = client.post(
                f"{OLLAMA}/api/chat",
                json={
                    "model": MODEL,
                    "messages": [
                        {"role": "system", "content": SYSTEM},
                        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                    ],
                    "format": DraftOutput.model_json_schema(),
                    "stream": False,
                    "keep_alive": 0,
                    "options": {
                        "temperature": 0,
                        "num_ctx": 2048,
                        "num_predict": 240,
                        "num_gpu": 0,
                    },
                },
            )
            response.raise_for_status()
            result = response.json()
        except (httpx.HTTPError, ValueError):
            raise Conflict(
                "Le moteur IA local (Ollama/Qwen) est indisponible. Rédige le brouillon manuellement."
            ) from None

    if result.get("done") is not True or result.get("done_reason") == "length":
        raise Conflict("Génération IA incomplète. Réessaie ou rédige manuellement.")
    output = DraftOutput.model_validate_json(result["message"]["content"])
    if not output.body or LINK_OR_ADDRESS.search(output.body):
        return None
    cleaned = output.body.strip()
    if PROMPT_INJECTION.search(cleaned):
        return None
    return cleaned or None


def create_channel_draft(
    repo: HistoryRepository,
    message_id: str,
    client: httpx.Client,
    *,
    tone: Tone = "professionnel",
    language: str = "auto",
) -> DraftResponse:
    eligibility = assess_draft_candidate(
        repo, message_id, tone=tone, language=language
    )
    if not eligibility.eligible or eligibility.context is None:
        raise Conflict(eligibility.reason or "Brouillon non justifié pour ce message.")

    body = call_local_llm_draft(client, eligibility.context)
    if not body:
        raise Conflict("Le modèle n’a pas produit de proposition fiable pour ce message.")

    with repo.db.sessions.begin() as session:
        draft = DraftResponse(
            user_id=repo.user_id,
            message_id=message_id,
            body_ciphertext=repo.db.encrypt(body),
            state="generated",
            version=1,
            updated_at=utcnow(),
        )
        session.add(draft)
        session.flush()
        repo.audit(session, "draft.generated", draft.id)
        return draft


def regenerate_draft(
    repo: HistoryRepository,
    draft_id: str,
    client: httpx.Client,
    *,
    tone: Tone = "professionnel",
    language: str = "auto",
) -> DraftResponse:
    """Regenerate a draft without ever overwriting an approved or manually edited draft."""
    with repo.db.sessions() as session:
        existing = repo.get(session, DraftResponse, draft_id)
        if existing.state in {"approved", "edited", "saved"}:
            raise Conflict(
                "Ce brouillon a déjà été modifié ou validé : crée une nouvelle proposition ou rouvre-le explicitement."
            )
        message_id = existing.message_id
        current_version = existing.version

    eligibility = assess_draft_candidate(
        repo, message_id, tone=tone, language=language
    )
    if not eligibility.eligible or eligibility.context is None:
        raise Conflict(eligibility.reason or "Régénération refusée pour ce message.")

    body = call_local_llm_draft(client, eligibility.context)
    if not body:
        raise Conflict("Le modèle n’a pas produit de nouvelle proposition fiable.")

    with repo.db.sessions.begin() as session:
        draft = repo.get(session, DraftResponse, draft_id)
        if draft.version != current_version or draft.state != "generated":
            raise Conflict("Ce brouillon a été modifié entre-temps.")
        draft.body_ciphertext = repo.db.encrypt(body)
        draft.version += 1
        draft.updated_at = utcnow()
        repo.audit(session, "draft.regenerated", draft.id)
        return draft


def list_all_drafts(
    repo: HistoryRepository, *, limit: int = 20, offset: int = 0
) -> list[dict]:
    """List drafts across ALL authorized channels with explicit delivery_mode."""
    with repo.db.sessions() as session:
        rows = session.execute(
            select(DraftResponse, Message, ConnectedSource.kind)
            .join(Message, Message.id == DraftResponse.message_id)
            .join(ConnectedSource, ConnectedSource.id == Message.source_id)
            .where(DraftResponse.user_id == repo.user_id)
            .order_by(DraftResponse.updated_at.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        items = []
        for draft, msg, source_kind in rows:
            items.append(
                {
                    "id": draft.id,
                    "message_id": draft.message_id,
                    "source_kind": source_kind,
                    "subject": repo.db.decrypt(msg.subject_ciphertext)
                    if msg.subject_ciphertext
                    else None,
                    "state": draft.state,
                    "version": draft.version,
                    "delivery_mode": "gmail_confirmed"
                    if source_kind == "gmail"
                    else "copy_only",
                    "updated_at": draft.updated_at,
                }
            )
        return items


def extract_tasks_for_message(
    db: HistoryDatabase, user_id: str, message_id: str
) -> int:
    """Generalize canonical task/reminder extraction to all text channels and reliable extractions."""
    repo = HistoryRepository(db, user_id)
    now = utcnow()
    created = 0
    with db.sessions() as session:
        msg = repo.get(session, Message, message_id)
        subject = db.decrypt(msg.subject_ciphertext) if msg.subject_ciphertext else ""
        base_text = db.decrypt(msg.content_ciphertext) if msg.content_ciphertext else ""
        ext_rows = session.scalars(
            select(AttachmentExtraction).where(
                AttachmentExtraction.user_id == user_id,
                AttachmentExtraction.message_id == msg.id,
                AttachmentExtraction.state == "extracted",
            )
        ).all()
        ext_texts = [
            (json.loads(db.decrypt(r.extracted_ciphertext)).get("text") or "")
            for r in ext_rows
            if r.extracted_ciphertext
        ]
        combined = "\n\n".join(p for p in (base_text, *ext_texts) if p)
        offsets = get_reminder_offsets_in(session, db, user_id)

    if not combined:
        return 0
    items = detect(subject, combined, msg.received_at)
    with db.sessions.begin() as session:
        for item in items:
            if item.due_at and item.due_at <= now:
                continue
            title = subject or (
                "Réunion détectée" if item.kind == "meeting" else "Échéance détectée"
            )
            finding = insert(Task).values(
                user_id=user_id,
                message_id=msg.id,
                title_ciphertext=db.encrypt(title),
                detected_kind=item.kind,
                due_at=item.due_at,
                detection_note=item.note,
                date_only=item.date_only,
            )
            task_id = session.scalar(
                finding.on_conflict_do_nothing(
                    index_elements=[Task.user_id, Task.message_id, Task.detected_kind]
                ).returning(Task.id)
            )
            if task_id is None:
                continue
            if item.due_at:
                sid = stable_reminder_id(user_id, msg.source_id, msg.remote_id, item.kind)
                session.add(
                    Reminder(
                        user_id=user_id,
                        task_id=task_id,
                        fire_at=alert_at(
                            item.due_at, item.kind, item.date_only, now, offsets=offsets
                        ),
                        stable_id=sid,
                        version=1,
                        delivery_key=build_delivery_key(sid, 1),
                    )
                )
            repo.audit(session, "task.extracted", task_id)
            created += 1
    return created


def create_manual_task(
    repo: HistoryRepository,
    *,
    title: str,
    local_due_at: datetime | None = None,
    message_id: str | None = None,
    kind: Literal["meeting", "deadline"] = "deadline",
) -> dict:
    now = utcnow()
    due_utc: datetime | None = None
    if local_due_at is not None:
        try:
            due_utc = exact_local(local_due_at)
        except (ValueError, OverflowError) as error:
            raise Conflict(str(error)) from None
        if due_utc <= now:
            raise Conflict("Choisis une date et une heure futures.")

    with repo.db.sessions.begin() as session:
        if message_id is not None:
            repo.get(session, Message, message_id)
        offsets = get_reminder_offsets_in(session, repo.db, repo.user_id)
        task = Task(
            user_id=repo.user_id,
            message_id=message_id,
            title_ciphertext=repo.db.encrypt(title.strip()[:200]),
            state="open",
            due_at=due_utc,
            detected_kind=kind,
            date_only=False,
        )
        session.add(task)
        session.flush()
        fire_at = None
        if due_utc is not None:
            sid = stable_reminder_id(repo.user_id, "manual", task.id, kind)
            fire_at = alert_at(due_utc, kind, False, now, offsets=offsets)
            session.add(
                Reminder(
                    user_id=repo.user_id,
                    task_id=task.id,
                    fire_at=fire_at,
                    state="scheduled",
                    stable_id=sid,
                    version=1,
                    delivery_key=build_delivery_key(sid, 1),
                )
            )
        repo.audit(session, "task.created_manual", task.id)
        return {
            "id": task.id,
            "message_id": task.message_id,
            "title": title.strip()[:200],
            "state": task.state,
            "due_at": due_utc,
            "fire_at": fire_at,
        }


def _ics_escape(value: str) -> str:
    # Strip any HTML tags and escape RFC 5545 control/reserved characters.
    no_html = re.sub(r"<[^>]*>", "", value)
    return (
        no_html.replace("\\", "\\\\")
        .replace("\r", "")
        .replace("\n", "\\n")
        .replace(";", "\\;")
        .replace(",", "\\,")[:200]
    )


def export_confirmed_ics(repo: HistoryRepository) -> str:
    """Export owner's confirmed open tasks with due dates as safe RFC 5545 ICS."""
    now_stamp = utcnow().astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//SmartNotify AI//Reminders//FR",
        "CALSCALE:GREGORIAN",
    ]
    with repo.db.sessions() as session:
        rows = session.execute(
            select(Task, Reminder)
            .join(Reminder, Reminder.task_id == Task.id)
            .where(
                Task.user_id == repo.user_id,
                Task.state == "open",
                Task.due_at.is_not(None),
                Reminder.user_id == repo.user_id,
                Reminder.state == "scheduled",
            )
            .order_by(Task.due_at)
            .limit(200)
        ).all()
        for task, reminder in rows:
            uid = f"{reminder.stable_id or task.id}@smartnotify.local"
            dtstart = task.due_at.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
            title = _ics_escape(repo.db.decrypt(task.title_ciphertext))
            lines.extend(
                [
                    "BEGIN:VEVENT",
                    f"UID:{uid}",
                    f"DTSTAMP:{now_stamp}",
                    f"DTSTART:{dtstart}",
                    f"SUMMARY:{title}",
                    "END:VEVENT",
                ]
            )
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def _unified_task_view(
    repo: HistoryRepository,
    task: Task,
    reminder: Reminder | None,
    source_kind: str,
    source_label: str,
    now: datetime,
    authority: str,
):
    from app.history_schemas import UnifiedTaskView

    if task.state == "cancelled":
        rem_state = "cancelled"
    elif task.state == "done":
        rem_state = "done"
    elif reminder is None:
        rem_state = "review" if task.detected_kind is not None else "none"
    elif reminder.state == "cancelled":
        rem_state = "cancelled"
    elif reminder.state == "done":
        rem_state = "done"
    else:
        rem_state = "due" if reminder.fire_at <= now else "scheduled"

    kind = task.detected_kind if task.detected_kind in {"meeting", "deadline"} else "task"
    return UnifiedTaskView(
        id=task.id,
        message_id=task.message_id,
        source_kind=source_kind,
        source_label=source_label,
        title=repo.db.decrypt(task.title_ciphertext),
        kind=kind,
        task_state=task.state,
        reminder_state=rem_state,
        due_at=task.due_at,
        fire_at=reminder.fire_at if reminder else None,
        date_only=task.date_only,
        note=task.detection_note,
        version=reminder.version if reminder else 1,
        sync_state=reminder.sync_state if reminder else "local_only",
        delivery_authority=authority,
    )


def list_unified_tasks(
    repo: HistoryRepository,
    *,
    limit: int = 50,
    offset: int = 0,
    state: str | None = None,
    source_kind: str | None = None,
):
    """Unified list of manual + multi-source tasks & reminders with zero duplicates."""
    from sqlalchemy import and_, case, func

    from app.gmail_reminder_sync import get_authority
    from app.history_schemas import Page

    now = utcnow()
    authority = get_authority(repo.db, repo.user_id).authority
    query = (
        select(Task, Reminder, ConnectedSource)
        .outerjoin(
            Reminder,
            and_(Reminder.task_id == Task.id, Reminder.user_id == Task.user_id),
        )
        .outerjoin(
            Message,
            and_(Message.id == Task.message_id, Message.user_id == Task.user_id),
        )
        .outerjoin(
            ConnectedSource,
            and_(
                ConnectedSource.id == Message.source_id,
                ConnectedSource.user_id == Task.user_id,
            ),
        )
        .where(Task.user_id == repo.user_id)
    )
    if state is not None:
        query = query.where(Task.state == state)
    if source_kind is not None:
        if source_kind == "manual":
            query = query.where(
                (ConnectedSource.kind == "manual") | (Task.message_id.is_(None))
            )
        else:
            query = query.where(ConnectedSource.kind == source_kind)

    order = case(
        (
            and_(
                Task.state == "open",
                Reminder.state == "scheduled",
                Reminder.fire_at <= now,
            ),
            0,
        ),
        (and_(Task.state == "open", Task.due_at.is_(None), Task.detected_kind.is_not(None)), 1),
        (Task.state == "open", 2),
        else_=3,
    )
    with repo.db.sessions() as session:
        total = int(session.scalar(select(func.count()).select_from(query.subquery())) or 0)
        rows = session.execute(
            query.order_by(order, Task.due_at.asc().nulls_last(), Task.id)
            .limit(limit)
            .offset(offset)
        ).all()
        items = []
        for task, reminder, src in rows:
            s_kind = src.kind if src is not None else "manual"
            s_label = (
                repo.db.decrypt(src.label_ciphertext)
                if src is not None
                else "Saisie locale"
            )
            items.append(
                _unified_task_view(repo, task, reminder, s_kind, s_label, now, authority)
            )
        return Page(items=items, total=total, limit=limit, offset=offset)


def _load_unified_task(repo: HistoryRepository, task_id: str):
    from sqlalchemy import and_

    from app.gmail_reminder_sync import get_authority

    now = utcnow()
    authority = get_authority(repo.db, repo.user_id).authority
    with repo.db.sessions() as session:
        row = session.execute(
            select(Task, Reminder, ConnectedSource)
            .outerjoin(
                Reminder,
                and_(Reminder.task_id == Task.id, Reminder.user_id == Task.user_id),
            )
            .outerjoin(
                Message,
                and_(Message.id == Task.message_id, Message.user_id == Task.user_id),
            )
            .outerjoin(
                ConnectedSource,
                and_(
                    ConnectedSource.id == Message.source_id,
                    ConnectedSource.user_id == Task.user_id,
                ),
            )
            .where(Task.user_id == repo.user_id, Task.id == task_id)
        ).one_or_none()
        if row is None:
            repo.get(session, Task, task_id)
        task, reminder, src = row
        s_kind = src.kind if src is not None else "manual"
        s_label = (
            repo.db.decrypt(src.label_ciphertext)
            if src is not None
            else "Saisie locale"
        )
        return _unified_task_view(repo, task, reminder, s_kind, s_label, now, authority)


def reschedule_or_confirm_task(
    repo: HistoryRepository,
    task_id: str,
    local_due_at: datetime,
    *,
    expected_version: int | None = None,
):
    """Confirm or reschedule any task (Gmail delegates to gmail_reminders sync rules; no duplicate reminders)."""
    from app.gmail_reminders import change_reminder

    with repo.db.sessions() as session:
        task = repo.get(session, Task, task_id)
        src_kind = "manual"
        if task.message_id:
            msg = session.scalar(repo.owned(Message).where(Message.id == task.message_id))
            if msg is not None:
                src = session.scalar(
                    repo.owned(ConnectedSource).where(ConnectedSource.id == msg.source_id)
                )
                if src is not None:
                    src_kind = src.kind
        is_gmail_detected = src_kind == "gmail" and task.detected_kind is not None

    if is_gmail_detected:
        change_reminder(
            repo,
            task_id,
            "scheduled",
            local_due_at,
            expected_version=expected_version,
        )
        return _load_unified_task(repo, task_id)

    now = utcnow()
    try:
        due = exact_local(local_due_at)
    except (ValueError, OverflowError) as error:
        raise Conflict(str(error)) from None
    if due <= now:
        raise Conflict("Choisis une date et une heure futures.")

    with repo.db.sessions.begin() as session:
        task = repo.get(session, Task, task_id)
        if task.state != "open":
            raise Conflict("Cette tâche est fermée ou annulée.")
        reminder = session.scalar(repo.owned(Reminder).where(Reminder.task_id == task.id))
        if (
            expected_version is not None
            and reminder is not None
            and reminder.version != expected_version
        ):
            raise Conflict("Cette tâche a été modifiée entre-temps. Actualise la liste.")
        offsets = get_reminder_offsets_in(session, repo.db, repo.user_id)
        kind = task.detected_kind if task.detected_kind in {"meeting", "deadline"} else "deadline"
        changed = task.due_at != due or bool(reminder and reminder.state != "scheduled")
        task.due_at = due
        task.date_only = False
        task.detection_note = None
        fire = alert_at(due, kind, False, now, offsets=offsets)
        if reminder is None:
            sid = stable_reminder_id(repo.user_id, src_kind, task.id, kind)
            session.add(
                Reminder(
                    user_id=repo.user_id,
                    task_id=task.id,
                    fire_at=fire,
                    state="scheduled",
                    stable_id=sid,
                    version=1,
                    delivery_key=build_delivery_key(sid, 1),
                )
            )
        else:
            reminder.fire_at = fire
            reminder.state = "scheduled"
            if changed:
                reminder.version += 1
                sid = reminder.stable_id or stable_reminder_id(
                    repo.user_id, src_kind, task.id, kind
                )
                reminder.stable_id = sid
                reminder.delivery_key = build_delivery_key(sid, reminder.version)
        repo.audit(session, "task.rescheduled", task.id)
    return _load_unified_task(repo, task_id)


def complete_task(repo: HistoryRepository, task_id: str):
    """Mark any open task as done and close its reminder respecting cloud sync authority."""
    from app.gmail_reminder_sync import enqueue_sync_mutation, get_authority_in

    now = utcnow()
    with repo.db.sessions.begin() as session:
        task = repo.get(session, Task, task_id)
        if task.state != "open":
            raise Conflict("Cette tâche est déjà terminée ou annulée.")
        auth = get_authority_in(session, repo.db, repo.user_id)
        reminder = session.scalar(repo.owned(Reminder).where(Reminder.task_id == task.id))
        is_gmail_cloud = auth.authority == "cloud" and task.detected_kind is not None
        if is_gmail_cloud and not auth.sync_channel_ready:
            raise Conflict(
                "Le déclencheur cloud est actif sans canal de synchronisation vérifié."
            )
        task.state = "done"
        if reminder is not None and reminder.state == "scheduled":
            reminder.state = "done"
            reminder.version += 1
            if reminder.stable_id:
                reminder.delivery_key = build_delivery_key(
                    reminder.stable_id, reminder.version
                )
            if is_gmail_cloud:
                enqueue_sync_mutation(
                    session,
                    repo.db,
                    repo.user_id,
                    task=task,
                    reminder=reminder,
                    operation="dismiss",
                    now=now,
                )
        repo.audit(session, "task.completed", task.id)
    return _load_unified_task(repo, task_id)


def cancel_task_reminder(repo: HistoryRepository, task_id: str):
    """Cancel the reminder of a task while keeping sync authority and version rules intact."""
    from app.gmail_reminder_sync import enqueue_sync_mutation, get_authority_in

    now = utcnow()
    with repo.db.sessions.begin() as session:
        task = repo.get(session, Task, task_id)
        if task.state != "open":
            raise Conflict("Cette tâche est déjà fermée ou annulée.")
        auth = get_authority_in(session, repo.db, repo.user_id)
        reminder = session.scalar(repo.owned(Reminder).where(Reminder.task_id == task.id))
        if reminder is None:
            raise Conflict("Aucun rappel programmé à annuler pour cette tâche.")
        is_gmail_cloud = auth.authority == "cloud" and task.detected_kind is not None
        if is_gmail_cloud and not auth.sync_channel_ready:
            raise Conflict(
                "Le déclencheur cloud est actif sans canal de synchronisation vérifié."
            )
        if reminder.state == "scheduled":
            reminder.state = "cancelled"
        reminder.version += 1
        if reminder.stable_id:
            reminder.delivery_key = build_delivery_key(
                reminder.stable_id, reminder.version
            )
        if is_gmail_cloud:
            enqueue_sync_mutation(
                session,
                repo.db,
                repo.user_id,
                task=task,
                reminder=reminder,
                operation="cancel",
                now=now,
            )
        repo.audit(session, "task.reminder_cancelled", task.id)
    return _load_unified_task(repo, task_id)


DRAFT_JOB_KIND = "generate_draft"


def enqueue_draft_job(repo: HistoryRepository, message_id: str) -> dict:
    """Validate draft eligibility upfront and enqueue a durable background job (202 Accepted)."""
    from app.jobs import requeue_on_content_change
    from app.models import ProcessingJob

    eligibility = assess_draft_candidate(repo, message_id)
    if not eligibility.eligible:
        raise Conflict(eligibility.reason or "Brouillon non justifié pour ce message.")

    with repo.db.sessions.begin() as session:
        requeue_on_content_change(
            session,
            user_id=repo.user_id,
            message_id=message_id,
            kind=DRAFT_JOB_KIND,
        )
        job = session.scalar(
            select(ProcessingJob).where(
                ProcessingJob.user_id == repo.user_id,
                ProcessingJob.idempotency_key == f"{DRAFT_JOB_KIND}:{message_id}",
            )
        )
        repo.audit(session, "draft.job_enqueued", message_id)
        return {
            "job_id": job.id,
            "kind": job.kind,
            "state": job.state,
            "message_id": job.message_id,
        }


def process_draft_jobs(
    db: HistoryDatabase,
    user_id: str,
    *,
    client: httpx.Client | None = None,
) -> dict[str, int]:
    """Process queued async draft jobs under model_slot (never sends any message)."""
    from collections import Counter

    from app.jobs import claim_job, finish_job

    totals: Counter[str] = Counter()
    repo = HistoryRepository(db, user_id)
    while job := claim_job(db, DRAFT_JOB_KIND, user_id=user_id, lease_seconds=120):
        try:
            if client is not None:
                create_channel_draft(repo, job.message_id, client)
            else:
                with httpx.Client(
                    timeout=httpx.Timeout(60, connect=5), trust_env=False
                ) as http:
                    create_channel_draft(repo, job.message_id, http)
            finish_job(db, job.id, job.lease_token, succeeded=True)
            totals["generated"] += 1
        except Conflict:
            finish_job(db, job.id, job.lease_token, succeeded=False, retry_delay=30)
            totals["deferred"] += 1
    return dict(totals)
