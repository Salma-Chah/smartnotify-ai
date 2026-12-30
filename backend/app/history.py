"""Owner-scoped queries and transactional writes for SmartNotify history."""

import json

from sqlalchemy import func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.db import HistoryDatabase
from app.history_schemas import (
    AttachmentView,
    ClassificationView,
    ContentState,
    DraftSummary,
    DraftUpdate,
    DraftView,
    FeedbackCreate,
    FeedbackView,
    MessageCreate,
    MessageDetail,
    MessageKind,
    MessageView,
    Page,
    Priority,
    ReminderState,
    ReminderView,
    SourceView,
    TaskState,
    TaskView,
    VoiceView,
)
from app.jobs import enqueue
from app.models import (
    Attachment,
    AuditEvent,
    Classification,
    ConnectedSource,
    DraftResponse,
    Feedback,
    ImportedMessageInfo,
    Message,
    Reminder,
    SendRequest,
    Task,
    VoiceRecording,
    utcnow,
)


class NotFound(RuntimeError):
    pass


class Conflict(RuntimeError):
    pass


def paginate(session: Session, statement, limit: int, offset: int):
    total = session.scalar(
        select(func.count()).select_from(statement.order_by(None).subquery())
    )
    return session.scalars(statement.limit(limit).offset(offset)).all(), total


class HistoryRepository:
    def __init__(self, db: HistoryDatabase, user_id: str) -> None:
        self.db = db
        self.user_id = user_id

    def owned(self, model):
        return select(model).where(model.user_id == self.user_id)

    def get(self, session: Session, model, record_id: str):
        result = session.scalar(self.owned(model).where(model.id == record_id))
        if result is None:
            raise NotFound
        return result

    def audit(
        self, session: Session, action: str, record_id: str | None = None
    ) -> None:
        session.add(
            AuditEvent(user_id=self.user_id, action=action, resource_id=record_id)
        )

    def message_view(self, message: Message, *, has_due: bool = False) -> MessageView:
        return MessageView(
            id=message.id,
            source_id=message.source_id,
            remote_id=message.remote_id,
            conversation_ref=message.conversation_ref,
            kind=message.kind,
            subject=self.db.decrypt(message.subject_ciphertext)
            if message.subject_ciphertext
            else None,
            content=self.db.decrypt(message.content_ciphertext)
            if message.content_ciphertext
            else None,
            content_state=message.content_state,
            transcription_language=message.transcription_language,
            priority=message.priority,
            is_read=message.read_at is not None,
            read_at=message.read_at,
            is_handled=message.handled_at is not None,
            handled_at=message.handled_at,
            has_due=has_due,
            received_at=message.received_at,
        )

    def _due_message_ids(self, session: Session, message_ids: list[str]) -> set[str]:
        if not message_ids:
            return set()
        rows = session.scalars(
            select(Task.message_id).where(
                Task.user_id == self.user_id,
                Task.state == "open",
                Task.message_id.in_(message_ids),
            )
        ).all()
        return {mid for mid in rows if mid is not None}

    def messages(
        self,
        *,
        limit: int,
        offset: int,
        priority: Priority | None = None,
        source_id: str | None = None,
        kind: MessageKind | None = None,
        content_state: ContentState | None = None,
        unread: bool | None = None,
        handled: bool | None = None,
        has_due: bool | None = None,
        q: str | None = None,
    ) -> Page[MessageView]:
        query = self.owned(Message).order_by(
            Message.received_at.desc(), Message.id.desc()
        )
        for column, value in (
            (Message.priority, priority),
            (Message.source_id, source_id),
            (Message.kind, kind),
            (Message.content_state, content_state),
        ):
            if value is not None:
                query = query.where(column == value)
        if unread is True:
            query = query.where(Message.read_at.is_(None))
        elif unread is False:
            query = query.where(Message.read_at.is_not(None))
        if handled is True:
            query = query.where(Message.handled_at.is_not(None))
        elif handled is False:
            query = query.where(Message.handled_at.is_(None))
        if has_due is not None:
            due_exists = (
                select(Task.id)
                .where(
                    Task.user_id == self.user_id,
                    Task.message_id == Message.id,
                    Task.state == "open",
                )
                .exists()
            )
            query = query.where(due_exists if has_due else ~due_exists)

        needle = q.strip().casefold() if q and q.strip() else None
        with self.db.sessions.begin() as session:
            if needle is None:
                items, total = paginate(session, query, limit, offset)
                due_ids = self._due_message_ids(session, [m.id for m in items])
                self.audit(session, "messages.list")
                return Page(
                    items=[
                        self.message_view(item, has_due=item.id in due_ids)
                        for item in items
                    ],
                    total=total,
                    limit=limit,
                    offset=offset,
                )
            # Apply all SQL filters first, then search decrypted text before pagination.
            candidates = session.scalars(query.limit(500)).all()
            matched: list[Message] = []
            for row in candidates:
                subj = (
                    self.db.decrypt(row.subject_ciphertext).casefold()
                    if row.subject_ciphertext
                    else ""
                )
                body = (
                    self.db.decrypt(row.content_ciphertext).casefold()
                    if row.content_ciphertext
                    else ""
                )
                if needle in subj or needle in body:
                    matched.append(row)
            total = len(matched)
            page_rows = matched[offset : offset + limit]
            due_ids = self._due_message_ids(session, [m.id for m in page_rows])
            self.audit(session, "messages.search")
            return Page(
                items=[
                    self.message_view(item, has_due=item.id in due_ids)
                    for item in page_rows
                ],
                total=total,
                limit=limit,
                offset=offset,
            )

    def set_message_state(
        self,
        message_id: str,
        *,
        is_read: bool | None = None,
        is_handled: bool | None = None,
    ) -> MessageView:
        now = utcnow()
        with self.db.sessions.begin() as session:
            msg = self.get(session, Message, message_id)
            if is_read is True:
                msg.read_at = msg.read_at or now
            elif is_read is False:
                msg.read_at = None
            if is_handled is True:
                msg.handled_at = msg.handled_at or now
            elif is_handled is False:
                msg.handled_at = None
            due_ids = self._due_message_ids(session, [msg.id])
            self.audit(session, "message.state_updated", msg.id)
            return self.message_view(msg, has_due=msg.id in due_ids)

    def message(self, message_id: str) -> MessageDetail:
        with self.db.sessions.begin() as session:
            message = self.get(session, Message, message_id)
            info = session.scalar(
                self.owned(ImportedMessageInfo).where(
                    ImportedMessageInfo.message_id == message_id
                )
            )
            origin = (
                json.loads(self.db.decrypt(info.details_ciphertext))
                if info is not None
                else {}
            )
            downloadable = (
                origin.get("gmail_parts", {}).keys()
                | origin.get("whatsapp_parts", {}).keys()
            )
            recording = session.scalar(
                self.owned(VoiceRecording).where(
                    VoiceRecording.message_id == message_id
                )
            )
            files = session.scalars(
                self.owned(Attachment)
                .where(Attachment.message_id == message_id)
                .order_by(Attachment.created_at, Attachment.id)
            )
            predictions = session.scalars(
                self.owned(Classification)
                .where(Classification.message_id == message_id)
                .order_by(Classification.created_at.desc(), Classification.id)
            )
            draft_ids = session.scalars(
                select(DraftResponse.id)
                .where(
                    DraftResponse.user_id == self.user_id,
                    DraftResponse.message_id == message_id,
                )
                .order_by(DraftResponse.created_at.desc(), DraftResponse.id)
            ).all()
            due_ids = self._due_message_ids(session, [message.id])
            self.audit(session, "message.read", message_id)
            return MessageDetail(
                **self.message_view(message, has_due=message.id in due_ids).model_dump(),
                attachments=[
                    AttachmentView(
                        id=file.id,
                        size_bytes=file.size_bytes,
                        media_type=file.media_type,
                        filename=self.db.decrypt(file.filename_ciphertext)
                        if file.filename_ciphertext
                        else None,
                        download_url=f"/api/v1/messages/{message_id}/attachments/{file.id}/download"
                        if file.id in downloadable
                        else None,
                    )
                    for file in files
                ],
                classifications=[
                    ClassificationView.model_validate(row) for row in predictions
                ],
                draft_ids=list(draft_ids),
                sender=origin.get("sender"),
                origin_url=origin.get("origin_url"),
                notification=origin.get("notification"),
                voice=VoiceView(
                    download_url=f"/api/v1/messages/{message_id}/audio",
                    media_type=recording.media_type,
                    size_bytes=recording.size_bytes,
                    duration_seconds=recording.duration_seconds,
                    transcribed_at=recording.transcribed_at,
                )
                if recording is not None
                else None,
            )

    def voice_audio(self, message_id: str) -> tuple[bytes, str]:
        with self.db.sessions.begin() as session:
            recording = session.scalar(
                self.owned(VoiceRecording).where(
                    VoiceRecording.message_id == message_id
                )
            )
            if recording is None:
                raise NotFound
            data = self.db.decrypt_bytes(recording.audio_ciphertext)
            self.audit(session, "voice.downloaded", message_id)
            return data, recording.media_type

    def add_message(self, item: MessageCreate) -> tuple[MessageView, bool]:
        subject = self.db.encrypt(item.subject) if item.subject is not None else None
        content = self.db.encrypt(item.content) if item.content is not None else None
        with self.db.sessions.begin() as session:
            source = self.get(session, ConnectedSource, item.source_id)
            if not source.enabled:
                raise Conflict("Cette source est désactivée.")
            message = session.scalar(
                insert(Message)
                .values(
                    user_id=self.user_id,
                    source_id=item.source_id,
                    remote_id=item.remote_id,
                    conversation_ref=item.conversation_ref,
                    kind=item.kind,
                    subject_ciphertext=subject,
                    content_ciphertext=content,
                    content_state=item.content_state,
                    transcription_language=item.transcription_language,
                    received_at=item.received_at or utcnow(),
                )
                .on_conflict_do_nothing(
                    index_elements=[Message.source_id, Message.remote_id]
                )
                .returning(Message)
            )
            if message is not None:
                if item.content_state != "missing":
                    enqueue(
                        session,
                        user_id=self.user_id,
                        message_id=message.id,
                        kind="classify_message",
                    )
                self.audit(session, "message.created", message.id)
                return self.message_view(message), True

            saved = session.scalar(
                self.owned(Message).where(
                    Message.source_id == item.source_id,
                    Message.remote_id == item.remote_id,
                )
            )
            stored = self.message_view(saved)
            comparable = (
                "kind",
                "subject",
                "content",
                "content_state",
                "conversation_ref",
                "transcription_language",
            )
            if any(
                getattr(item, name) != getattr(stored, name) for name in comparable
            ) or (
                item.received_at is not None and item.received_at != stored.received_at
            ):
                raise Conflict(
                    "Cet identifiant de source est déjà associé à un autre contenu."
                )
            return stored, False

    def set_priority(
        self,
        message_id: str,
        priority: Priority,
        *,
        note: str | None = None,
        allow_training: bool = False,
    ) -> MessageView:
        with self.db.sessions.begin() as session:
            current = self.get(session, Message, message_id)
            previous_priority = current.priority
            source_kind = session.scalar(
                select(ConnectedSource.kind).where(
                    ConnectedSource.id == current.source_id
                )
            )
            latest_model = session.scalar(
                select(Classification.model)
                .where(
                    Classification.user_id == self.user_id,
                    Classification.message_id == message_id,
                )
                .order_by(Classification.created_at.desc())
                .limit(1)
            )
            current.priority = priority
            current.priority_manual = True
            meta = {
                "previous_priority": previous_priority,
                "new_priority": priority,
                "model": latest_model,
                "source": source_kind,
                "allow_training": bool(allow_training),
                "note": note,
            }
            session.add(
                Feedback(
                    user_id=self.user_id,
                    message_id=message_id,
                    priority=priority,
                    note_ciphertext=self.db.encrypt(json.dumps(meta, ensure_ascii=True)),
                )
            )
            self.audit(session, "message.priority", message_id)
            return self.message_view(current)

    def sources(self, *, limit: int, offset: int) -> Page[SourceView]:
        with self.db.sessions() as session:
            items, total = paginate(
                session,
                self.owned(ConnectedSource).order_by(
                    ConnectedSource.created_at, ConnectedSource.id
                ),
                limit,
                offset,
            )
            return Page(
                items=[
                    SourceView(
                        id=item.id,
                        kind=item.kind,
                        label=self.db.decrypt(item.label_ciphertext),
                        enabled=item.enabled,
                    )
                    for item in items
                ],
                total=total,
                limit=limit,
                offset=offset,
            )

    def tasks(
        self, *, limit: int, offset: int, state: TaskState | None
    ) -> Page[TaskView]:
        query = self.owned(Task).order_by(Task.due_at.is_(None), Task.due_at, Task.id)
        if state is not None:
            query = query.where(Task.state == state)
        with self.db.sessions.begin() as session:
            items, total = paginate(session, query, limit, offset)
            self.audit(session, "tasks.list")
            return Page(
                items=[
                    TaskView(
                        id=item.id,
                        message_id=item.message_id,
                        title=self.db.decrypt(item.title_ciphertext),
                        state=item.state,
                        due_at=item.due_at,
                    )
                    for item in items
                ],
                total=total,
                limit=limit,
                offset=offset,
            )

    def reminders(
        self, *, limit: int, offset: int, state: ReminderState | None
    ) -> Page[ReminderView]:
        query = self.owned(Reminder).order_by(Reminder.fire_at, Reminder.id)
        if state is not None:
            query = query.where(Reminder.state == state)
        with self.db.sessions() as session:
            items, total = paginate(session, query, limit, offset)
            return Page(
                items=[ReminderView.model_validate(item) for item in items],
                total=total,
                limit=limit,
                offset=offset,
            )

    def draft_view(self, row: DraftResponse) -> DraftView:
        return DraftView(
            id=row.id,
            message_id=row.message_id,
            body=self.db.decrypt(row.body_ciphertext),
            state=row.state,
            version=row.version,
            updated_at=row.updated_at,
        )

    def draft(self, draft_id: str) -> DraftView:
        with self.db.sessions.begin() as session:
            draft = self.get(session, DraftResponse, draft_id)
            self.audit(session, "draft.read", draft_id)
            return self.draft_view(draft)

    def gmail_drafts(self, *, limit: int, offset: int) -> Page[DraftSummary]:
        query = (
            select(DraftResponse, Message.subject_ciphertext)
            .join(Message, Message.id == DraftResponse.message_id)
            .join(ConnectedSource, ConnectedSource.id == Message.source_id)
            .where(
                DraftResponse.user_id == self.user_id, ConnectedSource.kind == "gmail"
            )
        )
        with self.db.sessions() as session:
            total = session.scalar(select(func.count()).select_from(query.subquery()))
            rows = session.execute(
                query.order_by(DraftResponse.created_at.desc(), DraftResponse.id)
                .limit(limit)
                .offset(offset)
            )
            return Page(
                items=[
                    DraftSummary(
                        id=draft.id,
                        subject=self.db.decrypt(subject) if subject else None,
                        state=draft.state,
                    )
                    for draft, subject in rows
                ],
                total=total,
                limit=limit,
                offset=offset,
            )

    def edit_draft(self, draft_id: str, change: DraftUpdate) -> DraftView:
        with self.db.sessions.begin() as session:
            draft = session.scalar(
                update(DraftResponse)
                .where(
                    DraftResponse.user_id == self.user_id,
                    DraftResponse.id == draft_id,
                    DraftResponse.version == change.version,
                    DraftResponse.state.in_(("generated", "edited", "saved")),
                )
                .values(
                    body_ciphertext=self.db.encrypt(change.body),
                    state=change.state,
                    version=change.version + 1,
                    updated_at=utcnow(),
                )
                .returning(DraftResponse)
            )
            if draft is None:
                self.get(session, DraftResponse, draft_id)
                raise Conflict(
                    "Le brouillon a changé ou n’est plus modifiable. Recharge sa version actuelle."
                )
            self.audit(session, "draft.edited", draft_id)
            return self.draft_view(draft)

    def approve_draft(self, draft_id: str, version: int) -> DraftView:
        with self.db.sessions.begin() as session:
            draft = session.scalar(
                update(DraftResponse)
                .where(
                    DraftResponse.user_id == self.user_id,
                    DraftResponse.id == draft_id,
                    DraftResponse.version == version,
                    DraftResponse.state.in_(("generated", "edited", "saved")),
                    select(Message.id)
                    .join(ConnectedSource, ConnectedSource.id == Message.source_id)
                    .where(
                        Message.id == DraftResponse.message_id,
                        ConnectedSource.kind == "gmail",
                    )
                    .exists(),
                )
                .values(state="approved", version=version + 1, updated_at=utcnow())
                .returning(DraftResponse)
            )
            if draft is None:
                self.get(session, DraftResponse, draft_id)
                raise Conflict("Ce brouillon a changé ou ne peut plus être validé.")
            self.audit(session, "draft.approved", draft_id)
            return self.draft_view(draft)

    def reopen_draft(self, draft_id: str, version: int) -> DraftView:
        with self.db.sessions.begin() as session:
            draft = session.scalar(
                update(DraftResponse)
                .where(
                    DraftResponse.user_id == self.user_id,
                    DraftResponse.id == draft_id,
                    DraftResponse.version == version,
                    DraftResponse.state == "approved",
                    ~select(SendRequest.id)
                    .where(
                        SendRequest.user_id == self.user_id,
                        SendRequest.draft_id == DraftResponse.id,
                        SendRequest.state.in_(("sending", "sent", "unknown")),
                    )
                    .exists(),
                )
                .values(state="saved", version=version + 1, updated_at=utcnow())
                .returning(DraftResponse)
            )
            if draft is None:
                self.get(session, DraftResponse, draft_id)
                raise Conflict("Le brouillon a changé ou son envoi a déjà commencé.")
            self.audit(session, "draft.reopened", draft_id)
            return self.draft_view(draft)

    def add_feedback(self, item: FeedbackCreate) -> FeedbackView:
        with self.db.sessions.begin() as session:
            msg = self.get(session, Message, item.message_id)
            previous_priority = msg.priority
            source_kind = session.scalar(
                select(ConnectedSource.kind).where(ConnectedSource.id == msg.source_id)
            )
            latest_model = session.scalar(
                select(Classification.model)
                .where(
                    Classification.user_id == self.user_id,
                    Classification.message_id == item.message_id,
                )
                .order_by(Classification.created_at.desc())
                .limit(1)
            )
            # Keep Message priority and Feedback strictly synchronized; manual decision wins.
            msg.priority = item.priority
            msg.priority_manual = True
            meta = {
                "previous_priority": previous_priority,
                "new_priority": item.priority,
                "model": latest_model,
                "source": source_kind,
                "allow_training": bool(item.allow_training),
                "note": item.note,
            }
            feedback = Feedback(
                user_id=self.user_id,
                message_id=item.message_id,
                priority=item.priority,
                note_ciphertext=self.db.encrypt(json.dumps(meta, ensure_ascii=True)),
            )
            session.add(feedback)
            session.flush()
            self.audit(session, "feedback.created", feedback.id)
            return FeedbackView.model_validate(feedback)
