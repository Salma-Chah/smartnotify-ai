"""Owner-scoped Gmail credentials, sync checkpoints and message storage."""

import json
from dataclasses import dataclass
from hashlib import sha256
from secrets import token_urlsafe
from time import time

from sqlalchemy import or_, select, update
from sqlalchemy.dialects.sqlite import insert

from app.db import HistoryDatabase
from app.gmail import NormalizedMail
from app.gmail_oauth import DesktopClient, GmailError, OAuthTokens
from app.history import HistoryRepository, NotFound
from app.jobs import enqueue
from app.linkedin import LinkedInNotice, read_notice
from app.models import (
    Attachment,
    ConnectedSource,
    GmailSyncState,
    ImportedMessageInfo,
    Message,
    VipCompany,
    VipContact,
)

LEASE_SECONDS = 180


@dataclass(frozen=True)
class GmailAccount:
    email: str
    config: DesktopClient
    tokens: OAuthTokens

    def seal(self, db: HistoryDatabase) -> bytes:
        return db.encrypt(
            json.dumps(
                {
                    "email": self.email,
                    "client_id": self.config.client_id,
                    "client_secret": self.config.client_secret,
                    "access_token": self.tokens.access_token,
                    "refresh_token": self.tokens.refresh_token,
                    "expires_at": self.tokens.expires_at,
                }
            )
        )

    @classmethod
    def unseal(cls, db: HistoryDatabase, ciphertext: bytes) -> "GmailAccount":
        data = json.loads(db.decrypt(ciphertext))
        return cls(
            data["email"],
            DesktopClient(data["client_id"], data["client_secret"]),
            OAuthTokens(
                data["access_token"], data["refresh_token"], data["expires_at"]
            ),
        )


def connect_account(db: HistoryDatabase, user_id: str, account: GmailAccount) -> str:
    ref = sha256(account.email.encode()).hexdigest()
    repo = HistoryRepository(db, user_id)
    cipher = account.seal(db)
    with db.sessions.begin() as session:
        source = insert(ConnectedSource).values(
            user_id=user_id,
            kind="gmail",
            account_ref=ref,
            label_ciphertext=db.encrypt(f"Gmail · {account.email}"),
            enabled=True,
        )
        session.execute(
            source.on_conflict_do_update(
                index_elements=[
                    ConnectedSource.user_id,
                    ConnectedSource.kind,
                    ConnectedSource.account_ref,
                ],
                set_={"enabled": True},
            )
        )
        source_id = session.scalar(
            repo.owned(ConnectedSource)
            .with_only_columns(ConnectedSource.id)
            .where(ConnectedSource.kind == "gmail", ConnectedSource.account_ref == ref)
        )
        state = insert(GmailSyncState).values(
            user_id=user_id, source_id=source_id, oauth_ciphertext=cipher
        )
        session.execute(
            state.on_conflict_do_update(
                index_elements=[GmailSyncState.source_id],
                set_={
                    "oauth_ciphertext": cipher,
                    "lease_token": None,
                    "lease_until": None,
                },
            )
        )
        session.execute(
            update(ConnectedSource)
            .where(
                ConnectedSource.user_id == user_id,
                ConnectedSource.kind == "linkedin_notification",
                ConnectedSource.account_ref == ref,
            )
            .values(enabled=True)
        )
        repo.audit(session, "gmail.authorized", source_id)
        return source_id


class GmailStore:
    def __init__(self, db: HistoryDatabase, user_id: str, source_id: str) -> None:
        self.db = db
        self.user_id = user_id
        self.source_id = source_id
        self.repo = HistoryRepository(db, user_id)

    def _scope(self):
        return (
            GmailSyncState.user_id == self.user_id,
            GmailSyncState.source_id == self.source_id,
        )

    def claim(self) -> tuple[str, GmailSyncState] | None:
        lease = token_urlsafe(24)
        with self.db.sessions.begin() as session:
            row = session.scalar(
                update(GmailSyncState)
                .where(
                    *self._scope(),
                    GmailSyncState.oauth_ciphertext.is_not(None),
                    or_(
                        GmailSyncState.lease_until.is_(None),
                        GmailSyncState.lease_until <= int(time()),
                    ),
                    select(ConnectedSource.id)
                    .where(
                        ConnectedSource.id == self.source_id,
                        ConnectedSource.user_id == self.user_id,
                        ConnectedSource.enabled.is_(True),
                    )
                    .exists(),
                )
                .values(lease_token=lease, lease_until=int(time()) + LEASE_SECONDS)
                .returning(GmailSyncState)
            )
            return (lease, row) if row is not None else None

    def release(self, lease: str) -> None:
        with self.db.sessions.begin() as session:
            session.execute(
                update(GmailSyncState)
                .where(*self._scope(), GmailSyncState.lease_token == lease)
                .values(lease_token=None, lease_until=None)
            )

    def _touch(self, session, lease: str, **changes) -> None:
        now = int(time())
        found = session.scalar(
            update(GmailSyncState)
            .where(
                *self._scope(),
                GmailSyncState.lease_token == lease,
                GmailSyncState.lease_until > now,
            )
            .values(lease_until=now + LEASE_SECONDS, **changes)
            .returning(GmailSyncState.id)
        )
        if found is None:
            raise GmailError(
                "La synchronisation Gmail a été interrompue ou ce compte a été déconnecté."
            )

    def progress(self, lease: str, **changes) -> None:
        with self.db.sessions.begin() as session:
            self._touch(session, lease, **changes)

    def linkedin_source(self, session, mailbox: ConnectedSource) -> str:
        statement = insert(ConnectedSource).values(
            user_id=self.user_id,
            kind="linkedin_notification",
            account_ref=mailbox.account_ref,
            label_ciphertext=self.db.encrypt("LinkedIn via Gmail"),
            enabled=True,
        )
        session.execute(
            statement.on_conflict_do_update(
                index_elements=[
                    ConnectedSource.user_id,
                    ConnectedSource.kind,
                    ConnectedSource.account_ref,
                ],
                set_={"enabled": True},
            )
        )
        return session.scalar(
            self.repo.owned(ConnectedSource)
            .with_only_columns(ConnectedSource.id)
            .where(
                ConnectedSource.kind == "linkedin_notification",
                ConnectedSource.account_ref == mailbox.account_ref,
            )
        )

    def notice_priority(self, session, notice: LinkedInNotice) -> str:
        for value, model in ((notice.actor, VipContact), (notice.company, VipCompany)):
            if value:
                names = session.scalars(
                    self.repo.owned(model).with_only_columns(model.name_ciphertext)
                )
                if any(
                    self.db.decrypt(name).strip().casefold() == value.strip().casefold()
                    for name in names
                ):
                    return "P1"
        return "review"

    def save_mail(self, lease: str, mail: NormalizedMail) -> bool:
        notice = read_notice(mail)
        with self.db.sessions.begin() as session:
            self._touch(session, lease)
            mailbox = self.repo.get(session, ConnectedSource, self.source_id)
            seen = session.scalar(
                self.repo.owned(Message)
                .with_only_columns(Message.id)
                .join(ConnectedSource, Message.source_id == ConnectedSource.id)
                .where(
                    Message.remote_id == mail.remote_id,
                    ConnectedSource.account_ref == mailbox.account_ref,
                    ConnectedSource.kind.in_(("gmail", "linkedin_notification")),
                )
                .limit(1)
            )
            if seen is not None:
                return False
            source_id = (
                self.linkedin_source(session, mailbox) if notice else self.source_id
            )
            text = notice.preview if notice else mail.text
            message_id = session.scalar(
                insert(Message)
                .values(
                    user_id=self.user_id,
                    source_id=source_id,
                    remote_id=mail.remote_id,
                    conversation_ref=mail.thread_id,
                    kind="notification" if notice else "text",
                    received_at=mail.received_at,
                    subject_ciphertext=self.db.encrypt(mail.subject)
                    if mail.subject
                    else None,
                    content_ciphertext=self.db.encrypt(text) if text else None,
                    content_state=("partial" if text else "missing")
                    if notice
                    else mail.content_state,
                    priority=self.notice_priority(session, notice)
                    if notice
                    else "review",
                )
                .on_conflict_do_nothing(
                    index_elements=[Message.source_id, Message.remote_id]
                )
                .returning(Message.id)
            )
            if message_id is None:
                return False

            references = {}
            for part in () if notice else mail.attachments:
                item = Attachment(
                    user_id=self.user_id,
                    message_id=message_id,
                    filename_ciphertext=self.db.encrypt(part.filename),
                    media_type=part.media_type,
                    size_bytes=part.size,
                )
                session.add(item)
                session.flush()
                references[item.id] = part.remote_id
            session.add(
                ImportedMessageInfo(
                    user_id=self.user_id,
                    message_id=message_id,
                    details_ciphertext=self.db.encrypt(
                        json.dumps(
                            {
                                "sender": mail.sender,
                                "automated": mail.automated,
                                "origin_url": mail.origin_url,
                                "gmail_parts": references,
                                "notification": {
                                    "event": notice.event,
                                    "actor": notice.actor,
                                    "company": notice.company,
                                    "url": notice.url,
                                }
                                if notice
                                else None,
                            }
                        ),
                    ),
                )
            )
            if text is not None and notice is None:
                enqueue(
                    session,
                    user_id=self.user_id,
                    message_id=message_id,
                    kind="classify_message",
                )
            self.repo.audit(session, "gmail.message_imported", message_id)
            return True

    def pause(self) -> GmailAccount | None:
        with self.db.sessions.begin() as session:
            source = self.repo.get(session, ConnectedSource, self.source_id)
            if source.kind != "gmail":
                raise NotFound
            source.enabled = False
            session.execute(
                update(ConnectedSource)
                .where(
                    ConnectedSource.user_id == self.user_id,
                    ConnectedSource.kind == "linkedin_notification",
                    ConnectedSource.account_ref == source.account_ref,
                )
                .values(enabled=False)
            )
            ciphertext = session.scalar(
                update(GmailSyncState)
                .where(*self._scope())
                .values(lease_token=None, lease_until=None)
                .returning(GmailSyncState.oauth_ciphertext)
            )
            self.repo.audit(session, "gmail.disabled", self.source_id)
            return GmailAccount.unseal(self.db, ciphertext) if ciphertext else None

    def clear_credentials(self) -> None:
        with self.db.sessions.begin() as session:
            session.execute(
                update(GmailSyncState)
                .where(
                    *self._scope(),
                    select(ConnectedSource.id)
                    .where(
                        ConnectedSource.id == self.source_id,
                        ConnectedSource.enabled.is_(False),
                    )
                    .exists(),
                )
                .values(oauth_ciphertext=None, send_oauth_ciphertext=None)
            )
            self.repo.audit(session, "gmail.revoked", self.source_id)

    def download_context(self, message_id: str, attachment_id: str):
        with self.db.sessions() as session:
            source = self.repo.get(session, ConnectedSource, self.source_id)
            if source.kind != "gmail" or not source.enabled:
                raise NotFound
            message = self.repo.get(session, Message, message_id)
            attachment = self.repo.get(session, Attachment, attachment_id)
            if (
                message.source_id != self.source_id
                or attachment.message_id != message.id
            ):
                raise NotFound
            details = session.scalar(
                self.repo.owned(ImportedMessageInfo).where(
                    ImportedMessageInfo.message_id == message.id
                )
            )
            state = session.scalar(select(GmailSyncState).where(*self._scope()))
            if details is None or state is None or state.oauth_ciphertext is None:
                raise NotFound
            remote = (
                json.loads(self.db.decrypt(details.details_ciphertext))
                .get("gmail_parts", {})
                .get(attachment.id)
            )
            if remote is None:
                raise NotFound
            return (
                GmailAccount.unseal(self.db, state.oauth_ciphertext),
                state.oauth_ciphertext,
                message.remote_id,
                remote,
                attachment.size_bytes,
            )

    def replace_download_credentials(
        self, previous: bytes, account: GmailAccount
    ) -> None:
        with self.db.sessions.begin() as session:
            session.execute(
                update(GmailSyncState)
                .where(
                    *self._scope(),
                    GmailSyncState.oauth_ciphertext == previous,
                    select(ConnectedSource.id)
                    .where(
                        ConnectedSource.id == self.source_id,
                        ConnectedSource.enabled.is_(True),
                    )
                    .exists(),
                )
                .values(oauth_ciphertext=account.seal(self.db))
            )


def gmail_sources(
    db: HistoryDatabase, user_id: str
) -> list[tuple[ConnectedSource, GmailSyncState]]:
    with db.sessions() as session:
        return list(
            session.execute(
                select(ConnectedSource, GmailSyncState)
                .join(
                    GmailSyncState,
                    GmailSyncState.source_id == ConnectedSource.id,
                )
                .where(
                    ConnectedSource.user_id == user_id,
                    GmailSyncState.user_id == user_id,
                )
                .order_by(ConnectedSource.created_at)
            )
        )
