"""Archive Telegram voice notes for one authenticated local account."""

import json
from datetime import UTC, datetime
from hashlib import sha256

from sqlalchemy import select, update
from sqlalchemy.dialects.sqlite import insert

from app.audio_validation import AudioInfo
from app.connector_fields import clean_field
from app.db import HistoryDatabase
from app.history import HistoryRepository
from app.jobs import enqueue, requeue_on_content_change
from app.models import (
    Attachment,
    ConnectedSource,
    ImportedMessageInfo,
    Message,
    TelegramBinding,
    VoiceRecording,
    utcnow,
)
from app.schemas import TranscriptionResult


class TelegramHistoryError(RuntimeError):
    pass


def bound_owner(db: HistoryDatabase, bot_id: str) -> str | None:
    with db.sessions() as session:
        return session.scalar(
            select(TelegramBinding.user_id).where(TelegramBinding.bot_id == bot_id)
        )


def telegram_time(value: object) -> datetime:
    if type(value) is int and 0 < value < 253402300800:
        return datetime.fromtimestamp(value, tz=UTC)
    return utcnow()


def reference(text: str) -> str:
    return sha256(text.encode("ascii")).hexdigest()


class TelegramHistory:
    def __init__(
        self, db: HistoryDatabase, *, owner_id: str, bot_id: str, username: str
    ) -> None:
        self.db = db
        self.owner_id = owner_id
        self.bot_id = bot_id
        self.repo = HistoryRepository(db, owner_id)
        with db.sessions.begin() as session:
            source = insert(ConnectedSource).values(
                user_id=owner_id,
                kind="telegram",
                account_ref=bot_id,
                label_ciphertext=db.encrypt(f"Telegram · @{username}"),
                enabled=False,
            )
            session.execute(
                source.on_conflict_do_nothing(
                    index_elements=[
                        ConnectedSource.user_id,
                        ConnectedSource.kind,
                        ConnectedSource.account_ref,
                    ],
                )
            )
            self.source_id = session.scalar(
                self.repo.owned(ConnectedSource)
                .with_only_columns(ConnectedSource.id)
                .where(
                    ConnectedSource.kind == "telegram",
                    ConnectedSource.account_ref == bot_id,
                )
            )
            session.execute(
                insert(TelegramBinding)
                .values(user_id=owner_id, bot_id=bot_id, source_id=self.source_id)
                .on_conflict_do_nothing(index_elements=[TelegramBinding.bot_id])
            )
            binding = session.scalar(
                select(TelegramBinding).where(TelegramBinding.bot_id == bot_id)
            )
            if binding.user_id != owner_id:
                raise TelegramHistoryError(
                    "Ce bot est déjà rattaché à un autre compte SmartNotify."
                )
            self._binding_id = binding.id

    def _chat(self, session) -> int | None:
        encrypted = session.scalar(
            self.repo.owned(TelegramBinding)
            .with_only_columns(TelegramBinding.chat_id_ciphertext)
            .where(TelegramBinding.id == self._binding_id)
        )
        return int(self.db.decrypt(encrypted)) if encrypted else None

    def chat_id(self) -> int | None:
        with self.db.sessions() as session:
            return self._chat(session)

    def pair(self, chat_id: int) -> None:
        with self.db.sessions.begin() as session:
            updated = session.scalar(
                update(TelegramBinding)
                .where(
                    TelegramBinding.id == self._binding_id,
                    TelegramBinding.user_id == self.owner_id,
                    TelegramBinding.chat_id_ciphertext.is_(None),
                )
                .values(chat_id_ciphertext=self.db.encrypt(str(chat_id)))
                .returning(TelegramBinding.id)
            )
            if updated is None:
                if self._chat(session) != chat_id:
                    raise TelegramHistoryError(
                        "Un autre chat est associé. Dissocie-le avant de continuer."
                    )
                return
            session.execute(
                update(ConnectedSource)
                .where(
                    ConnectedSource.id == self.source_id,
                    ConnectedSource.user_id == self.owner_id,
                )
                .values(enabled=True)
            )
            self.repo.audit(session, "telegram.paired", self.source_id)

    def unpair(self, chat_id: int) -> None:
        with self.db.sessions.begin() as session:
            if self._chat(session) != chat_id:
                return
            session.execute(
                update(TelegramBinding)
                .where(
                    TelegramBinding.id == self._binding_id,
                    TelegramBinding.user_id == self.owner_id,
                )
                .values(chat_id_ciphertext=None)
            )
            session.execute(
                update(ConnectedSource)
                .where(
                    ConnectedSource.id == self.source_id,
                    ConnectedSource.user_id == self.owner_id,
                )
                .values(enabled=False)
            )
            self.repo.audit(session, "telegram.unpaired", self.source_id)

    def _conversation(self, chat_id: int) -> str:
        return reference(f"telegram:{self.bot_id}:{chat_id}")

    def _remote(self, chat_id: int, message_id: int) -> str:
        return reference(f"telegram:{self.bot_id}:{chat_id}:{message_id}")

    def _recordings(self, chat_id: int):
        return (
            self.repo.owned(VoiceRecording)
            .join(Message, VoiceRecording.message_id == Message.id)
            .where(
                Message.user_id == self.owner_id,
                Message.source_id == self.source_id,
                Message.conversation_ref == self._conversation(chat_id),
            )
        )

    def find(self, chat_id: int, message_id: int) -> VoiceRecording | None:
        with self.db.sessions() as session:
            return session.scalar(
                self._recordings(chat_id).where(
                    Message.remote_id == self._remote(chat_id, message_id)
                )
            )

    def next_pending(self, chat_id: int) -> VoiceRecording | None:
        with self.db.sessions() as session:
            return session.scalar(
                self._recordings(chat_id)
                .where(VoiceRecording.transcribed_at.is_(None))
                .order_by(Message.received_at, Message.id)
                .limit(1)
            )

    def save(
        self,
        chat_id: int,
        message_id: int,
        *,
        received_at: datetime,
        audio: bytes,
        info: AudioInfo,
    ) -> VoiceRecording:
        ciphertext = self.db.encrypt_bytes(audio)
        remote_id = self._remote(chat_id, message_id)
        with self.db.sessions.begin() as session:
            if self._chat(session) != chat_id:
                raise TelegramHistoryError(
                    "Ce chat ne dispose plus d’un historique associé."
                )
            local_id = session.scalar(
                insert(Message)
                .values(
                    user_id=self.owner_id,
                    source_id=self.source_id,
                    kind="voice",
                    content_state="missing",
                    conversation_ref=self._conversation(chat_id),
                    remote_id=remote_id,
                    received_at=received_at,
                )
                .on_conflict_do_nothing(
                    index_elements=[Message.source_id, Message.remote_id]
                )
                .returning(Message.id)
            )
            if local_id is None:
                existing = session.scalar(
                    self._recordings(chat_id).where(Message.remote_id == remote_id)
                )
                if existing is None:
                    raise TelegramHistoryError(
                        "Ce message existe déjà sous une autre forme dans l’historique."
                    )
                return existing
            recording = VoiceRecording(
                user_id=self.owner_id,
                message_id=local_id,
                audio_ciphertext=ciphertext,
                media_type=info.media_type,
                size_bytes=len(audio),
                duration_seconds=info.duration_seconds,
            )
            session.add(recording)
            self.repo.audit(session, "telegram.voice_saved", local_id)
            return recording

    def read_audio(self, chat_id: int, recording_id: str) -> bytes:
        with self.db.sessions() as session:
            recording = session.scalar(
                self._recordings(chat_id).where(VoiceRecording.id == recording_id)
            )
            if recording is None:
                raise TelegramHistoryError("Le vocal archivé est introuvable.")
            return self.db.decrypt_bytes(recording.audio_ciphertext)

    def finish(
        self, chat_id: int, recording_id: str, result: TranscriptionResult
    ) -> None:
        eligible = (
            self._recordings(chat_id)
            .with_only_columns(VoiceRecording.id)
            .where(VoiceRecording.id == recording_id)
        )
        text = result.text.strip()
        with self.db.sessions.begin() as session:
            if self._chat(session) != chat_id:
                raise TelegramHistoryError("L’association du chat a été retirée.")
            message_id = session.scalar(
                update(VoiceRecording)
                .where(
                    VoiceRecording.id.in_(eligible),
                    VoiceRecording.transcribed_at.is_(None),
                )
                .values(transcribed_at=utcnow())
                .returning(VoiceRecording.message_id)
            )
            if message_id is None:
                return
            if text:
                session.execute(
                    update(Message)
                    .where(Message.id == message_id, Message.user_id == self.owner_id)
                    .values(
                        content_ciphertext=self.db.encrypt(text),
                        content_state="content_available",
                        transcription_language=result.language,
                    )
                )
                requeue_on_content_change(
                    session,
                    user_id=self.owner_id,
                    message_id=message_id,
                    kind="classify_message",
                )
            self.repo.audit(session, "telegram.voice_transcribed", message_id)

    def save_text(
        self,
        chat_id: int,
        message_id: int,
        *,
        received_at: datetime,
        text: str,
    ) -> str | None:
        cleaned = clean_field(text, 200_000)
        if not cleaned:
            return None
        remote_id = self._remote(chat_id, message_id)
        with self.db.sessions.begin() as session:
            if self._chat(session) != chat_id:
                raise TelegramHistoryError(
                    "Ce chat ne dispose plus d’un historique associé."
                )
            local_id = session.scalar(
                insert(Message)
                .values(
                    user_id=self.owner_id,
                    source_id=self.source_id,
                    kind="text",
                    content_state="content_available",
                    content_ciphertext=self.db.encrypt(cleaned),
                    conversation_ref=self._conversation(chat_id),
                    remote_id=remote_id,
                    received_at=received_at,
                )
                .on_conflict_do_nothing(
                    index_elements=[Message.source_id, Message.remote_id]
                )
                .returning(Message.id)
            )
            if local_id is None:
                return None
            enqueue(
                session,
                user_id=self.owner_id,
                message_id=local_id,
                kind="classify_message",
            )
            self.repo.audit(session, "telegram.text_saved", local_id)
            return local_id

    def save_media(
        self,
        chat_id: int,
        message_id: int,
        *,
        received_at: datetime,
        file_id: str,
        media_type: str,
        filename: str | None = None,
        size_bytes: int = 0,
        caption: str | None = None,
    ) -> str | None:
        cleaned_caption = clean_field(caption, 200_000)
        cleaned_name = clean_field(filename, 300)
        cleaned_mime = clean_field(media_type, 128) or "application/octet-stream"
        remote_id = self._remote(chat_id, message_id)
        with self.db.sessions.begin() as session:
            if self._chat(session) != chat_id:
                raise TelegramHistoryError(
                    "Ce chat ne dispose plus d’un historique associé."
                )
            local_id = session.scalar(
                insert(Message)
                .values(
                    user_id=self.owner_id,
                    source_id=self.source_id,
                    kind="notification",
                    content_state="partial" if cleaned_caption else "missing",
                    content_ciphertext=self.db.encrypt(cleaned_caption)
                    if cleaned_caption
                    else None,
                    conversation_ref=self._conversation(chat_id),
                    remote_id=remote_id,
                    received_at=received_at,
                )
                .on_conflict_do_nothing(
                    index_elements=[Message.source_id, Message.remote_id]
                )
                .returning(Message.id)
            )
            if local_id is None:
                return None
            attachment = Attachment(
                user_id=self.owner_id,
                message_id=local_id,
                filename_ciphertext=self.db.encrypt(cleaned_name)
                if cleaned_name
                else None,
                media_type=cleaned_mime,
                size_bytes=max(0, int(size_bytes)),
            )
            session.add(attachment)
            session.flush()
            session.add(
                ImportedMessageInfo(
                    user_id=self.owner_id,
                    message_id=local_id,
                    details_ciphertext=self.db.encrypt(
                        json.dumps({"telegram_parts": {attachment.id: file_id}})
                    ),
                )
            )
            enqueue(
                session,
                user_id=self.owner_id,
                message_id=local_id,
                kind="extract_media",
            )
            if cleaned_caption:
                enqueue(
                    session,
                    user_id=self.owner_id,
                    message_id=local_id,
                    kind="classify_message",
                )
            self.repo.audit(session, "telegram.media_saved", local_id)
            return local_id
