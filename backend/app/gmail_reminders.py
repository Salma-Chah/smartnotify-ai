"""Detect Gmail reminders and manage their owner-scoped schedule."""

from collections import Counter
from datetime import datetime, timedelta

from cryptography.fernet import InvalidToken
from sqlalchemy import and_, case, func, select, update
from sqlalchemy.dialects.sqlite import insert

from app.db import HistoryDatabase
from app.gmail_reminder_sync import (
    AuthorityMode,
    build_delivery_key,
    enqueue_sync_mutation,
    get_authority,
    get_authority_in,
    get_reminder_offsets,
    get_reminder_offsets_in,
    stable_reminder_id,
)
from app.history import Conflict, HistoryRepository
from app.history_schemas import GmailReminderView, Page
from app.jobs import claim_job, enqueue, finish_job, finish_job_in
from app.models import ConnectedSource, Message, ProcessingJob, Reminder, Task, utcnow
from app.reminder_dates import Kind, alert_at, detect, exact_local

JOB = "detect_gmail_reminders"
SELF_REMINDER_PREFIXES = (
    "rappel smartnotify",
    "smartnotify · activation cloud",
)


def _is_self_reminder_subject(subject: str) -> bool:
    folded = subject.strip().casefold()
    return any(folded.startswith(prefix) for prefix in SELF_REMINDER_PREFIXES)


def scan_gmail(db: HistoryDatabase, owner: str) -> Counter:
    with db.sessions.begin() as session:
        ids = session.scalars(
            select(Message.id)
            .join(ConnectedSource, ConnectedSource.id == Message.source_id)
            .where(
                Message.user_id == owner,
                ConnectedSource.kind == "gmail",
                ConnectedSource.enabled.is_(True),
                Message.kind == "text",
                Message.content_state == "content_available",
                Message.received_at >= utcnow() - timedelta(days=14),
                ~select(ProcessingJob.id)
                .where(
                    ProcessingJob.message_id == Message.id, ProcessingJob.kind == JOB
                )
                .exists(),
            )
        ).all()
        for message_id in ids:
            enqueue(session, user_id=owner, message_id=message_id, kind=JOB)

    totals = Counter()
    repo = HistoryRepository(db, owner)
    while job := claim_job(db, JOB, user_id=owner, source_kinds=("gmail",)):
        try:
            with db.sessions() as session:
                message = session.scalar(
                    repo.owned(Message)
                    .join(ConnectedSource, ConnectedSource.id == Message.source_id)
                    .where(
                        Message.id == job.message_id,
                        ConnectedSource.enabled.is_(True),
                        Message.content_state == "content_available",
                    )
                )
            subject = (
                db.decrypt(message.subject_ciphertext)
                if message and message.subject_ciphertext
                else ""
            )
            offsets = get_reminder_offsets(db, owner)
            activity = (
                detect(
                    subject, db.decrypt(message.content_ciphertext), message.received_at
                )
                if message and not _is_self_reminder_subject(subject)
                else []
            )
            now = utcnow()
            with db.sessions.begin() as session:
                if not finish_job_in(session, job.id, job.lease_token, succeeded=True):
                    continue
                for item in activity:
                    if item.due_at and item.due_at <= now:
                        continue
                    title = subject or (
                        "Réunion Gmail"
                        if item.kind == "meeting"
                        else "Date limite Gmail"
                    )
                    finding = insert(Task).values(
                        user_id=owner,
                        message_id=job.message_id,
                        title_ciphertext=db.encrypt(title),
                        detected_kind=item.kind,
                        due_at=item.due_at,
                        detection_note=item.note,
                        date_only=item.date_only,
                    )
                    task_id = session.scalar(
                        finding.on_conflict_do_update(
                            index_elements=[
                                Task.user_id,
                                Task.message_id,
                                Task.detected_kind,
                            ],
                            set_={
                                "due_at": finding.excluded.due_at,
                                "date_only": finding.excluded.date_only,
                                "detection_note": finding.excluded.detection_note,
                            },
                            where=and_(
                                Task.state == "open",
                                Task.due_at.is_(None),
                                finding.excluded.due_at.is_not(None),
                            ),
                        ).returning(Task.id)
                    )
                    if task_id is None:
                        continue
                    if item.due_at and message is not None:
                        sid = stable_reminder_id(
                            owner, message.source_id, message.remote_id, item.kind
                        )
                        session.add(
                            Reminder(
                                user_id=owner,
                                task_id=task_id,
                                fire_at=alert_at(
                                    item.due_at,
                                    item.kind,
                                    item.date_only,
                                    now,
                                    offsets=offsets,
                                ),
                                stable_id=sid,
                                version=1,
                                delivery_key=build_delivery_key(sid, 1),
                            )
                        )
                    repo.audit(session, "gmail.reminder_detected", task_id)
                    totals["scheduled" if item.due_at else "review"] += 1
        except InvalidToken:
            finish_job(db, job.id, job.lease_token, succeeded=False)
            totals["error"] += 1
    return totals


def view(
    repo: HistoryRepository,
    task: Task,
    reminder: Reminder | None,
    now: datetime,
    *,
    authority: AuthorityMode = "local",
) -> GmailReminderView:
    if task.state == "cancelled":
        state = "cancelled"
    elif reminder is None:
        state = "review"
    elif reminder.state in {"done", "cancelled"}:
        state = "dismissed"
    else:
        state = "due" if reminder.fire_at <= now else "scheduled"
    return GmailReminderView(
        id=task.id,
        message_id=task.message_id,
        title=repo.db.decrypt(task.title_ciphertext),
        kind=task.detected_kind,
        state=state,
        due_at=task.due_at,
        fire_at=reminder.fire_at if reminder else None,
        note=task.detection_note,
        date_only=task.date_only,
        mobile_state=reminder.mobile_state if reminder else None,
        stable_id=reminder.stable_id if reminder else None,
        version=reminder.version if reminder else 1,
        sync_state=reminder.sync_state if reminder else "local_only",
        synced_version=reminder.synced_version if reminder else 0,
        cloud_state=reminder.cloud_state if reminder else None,
        delivery_authority=authority,
    )


def list_reminders(
    repo: HistoryRepository, limit: int, offset: int
) -> Page[GmailReminderView]:
    now = utcnow()
    authority = get_authority(repo.db, repo.user_id).authority
    query = (
        select(Task, Reminder)
        .outerjoin(
            Reminder,
            and_(Reminder.task_id == Task.id, Reminder.user_id == Task.user_id),
        )
        .where(Task.user_id == repo.user_id, Task.detected_kind.is_not(None))
    )
    order = case(
        (
            and_(
                Task.state == "open",
                Reminder.state == "scheduled",
                Reminder.fire_at <= now,
            ),
            0,
        ),
        (and_(Task.state == "open", Reminder.id.is_(None)), 1),
        (and_(Task.state == "open", Reminder.state == "scheduled"), 2),
        else_=3,
    )
    with repo.db.sessions() as session:
        total = session.scalar(select(func.count()).select_from(query.subquery()))
        rows = session.execute(
            query.order_by(order, Task.due_at, Task.id).limit(limit).offset(offset)
        )
        return Page(
            items=[
                view(repo, task, reminder, now, authority=authority)
                for task, reminder in rows
            ],
            total=total,
            limit=limit,
            offset=offset,
        )


def change_reminder(
    repo: HistoryRepository,
    task_id: str,
    action: str,
    local_due: datetime | None = None,
    *,
    expected_version: int | None = None,
) -> GmailReminderView:
    now = utcnow()
    try:
        due = exact_local(local_due) if local_due is not None else None
    except (ValueError, OverflowError) as error:
        raise Conflict(str(error)) from None
    if due and due <= now:
        raise Conflict("Choisis une date et une heure futures.")
    with repo.db.sessions.begin() as session:
        auth = get_authority_in(session, repo.db, repo.user_id)
        if auth.authority in {"handover_to_cloud", "handover_to_local", "suspended"}:
            raise Conflict(
                "Bascule ou synchronisation cloud en cours/suspendue : résous l’état avant de modifier ce rappel."
            )
        if auth.authority == "cloud" and not auth.sync_channel_ready:
            raise Conflict(
                "Le déclencheur cloud est actif sans canal de synchronisation vérifié : "
                "mets le cloud en pause ou active la synchronisation authentifiée avant de modifier localement."
            )
        task = session.scalar(
            update(Task)
            .where(
                Task.id == task_id,
                Task.user_id == repo.user_id,
                Task.detected_kind.is_not(None),
                Task.state == "open",
            )
            .values(state="cancelled" if action == "cancel" else Task.state)
            .returning(Task)
        )
        if task is None:
            repo.get(session, Task, task_id)
            raise Conflict("Ce rappel Gmail est fermé ou indisponible.")
        reminder = session.scalar(
            repo.owned(Reminder).where(Reminder.task_id == task.id)
        )
        if (
            expected_version is not None
            and reminder is not None
            and reminder.version != expected_version
        ):
            raise Conflict(
                "Ce rappel a été modifié entre-temps. Actualise la liste avant de réessayer."
            )
        msg = session.scalar(
            repo.owned(Message).where(Message.id == task.message_id)
        )
        sid = (
            reminder.stable_id
            if reminder and reminder.stable_id
            else (
                stable_reminder_id(
                    repo.user_id, msg.source_id, msg.remote_id, task.detected_kind
                )
                if msg is not None and task.detected_kind is not None
                else None
            )
        )
        offsets = get_reminder_offsets_in(session, repo.db, repo.user_id)
        if due:
            if reminder is not None and (
                reminder.mobile_state in {"sending", "unknown"}
                or reminder.cloud_state in {"sending", "unknown"}
            ):
                raise Conflict(
                    "Pendant un envoi en cours ou incertain, la date reste verrouillée."
                )
            changed = task.due_at != due or bool(
                reminder and reminder.state != "scheduled"
            )
            kind: Kind = task.detected_kind
            task.due_at, task.date_only, task.detection_note = due, False, None
            fire = alert_at(due, kind, False, now, offsets=offsets)
            if reminder is None:
                reminder = Reminder(
                    task_id=task.id,
                    user_id=repo.user_id,
                    fire_at=fire,
                    state="scheduled",
                    stable_id=sid,
                    version=1,
                    delivery_key=build_delivery_key(sid, 1) if sid else None,
                )
                session.add(reminder)
                session.flush()
            else:
                reminder.fire_at, reminder.state = fire, "scheduled"
                if sid:
                    reminder.stable_id = sid
                if changed:
                    reminder.version += 1
                    if sid:
                        reminder.delivery_key = build_delivery_key(sid, reminder.version)
                    if reminder.mobile_state != "sent":
                        reminder.mobile_state = None
                        reminder.mobile_updated_at = None
                        reminder.mobile_message_id = None
            if auth.authority == "cloud":
                enqueue_sync_mutation(
                    session,
                    repo.db,
                    repo.user_id,
                    task=task,
                    reminder=reminder,
                    operation="upsert",
                    now=now,
                )
        elif action == "dismiss":
            if (
                reminder is None
                or reminder.state != "scheduled"
                or reminder.fire_at > now
            ):
                raise Conflict("Ce rappel n’est pas à traiter pour le moment.")
            reminder.state = "done"
            reminder.version += 1
            if sid:
                reminder.stable_id = sid
                reminder.delivery_key = build_delivery_key(sid, reminder.version)
            if auth.authority == "cloud":
                enqueue_sync_mutation(
                    session,
                    repo.db,
                    repo.user_id,
                    task=task,
                    reminder=reminder,
                    operation="dismiss",
                    now=now,
                )
        else:
            # Cancellation: preserve already-delivered status (never erase mobile_state/cloud_state == 'sent').
            if reminder is not None:
                if reminder.state == "scheduled":
                    reminder.state = "cancelled"
                reminder.version += 1
                if sid:
                    reminder.stable_id = sid
                    reminder.delivery_key = build_delivery_key(sid, reminder.version)
                if auth.authority == "cloud":
                    enqueue_sync_mutation(
                        session,
                        repo.db,
                        repo.user_id,
                        task=task,
                        reminder=reminder,
                        operation="cancel",
                        now=now,
                    )
            elif auth.authority == "cloud":
                enqueue_sync_mutation(
                    session,
                    repo.db,
                    repo.user_id,
                    task=task,
                    reminder=None,
                    operation="cancel",
                    now=now,
                )
        repo.audit(session, f"gmail.reminder_{action}", task.id)
        return view(repo, task, reminder, now, authority=auth.authority)
