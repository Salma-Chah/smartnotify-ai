"""Explicit, owner-scoped delivery of an approved Gmail reply."""

import base64
import re
from dataclasses import replace
from datetime import timedelta
from email.message import EmailMessage
from email.policy import SMTP
from threading import Lock
from time import time

import httpx
from sqlalchemy import select, update
from sqlalchemy.dialects.sqlite import insert

from app.gmail import API_URL, GmailClient, identifier
from app.gmail_history import GmailAccount, GmailStore
from app.gmail_oauth import (
    SEND_SCOPES,
    GmailAuthRequired,
    GmailError,
    await_google_consent,
    get_tokens,
)
from app.history import Conflict, HistoryRepository
from app.history_schemas import DraftDelivery, DraftSend
from app.models import (
    ConnectedSource,
    DraftResponse,
    GmailSyncState,
    Message,
    SendRequest,
    utcnow,
)

USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
MESSAGE_ID = re.compile(
    r"<[!#-'*+\-/0-9=?A-Z^_`a-z{|}~.]+@[!#-'*+\-/0-9=?A-Z^_`a-z{|}~.]+>"
)
consent_lock = Lock()


def single_address(value: str) -> str:
    parsed = EmailMessage(policy=SMTP)
    try:
        parsed["To"] = value
        header = parsed["To"]
        if not header.defects and len(header.addresses) == 1:
            address = header.addresses[0]
            if address.username and address.domain and len(address.addr_spec) <= 254:
                return address.addr_spec
    except (ValueError, IndexError):
        pass
    raise Conflict("L’adresse de réponse du mail d’origine est ambiguë ou invalide.")


def reply_headers(origin: dict, thread: str) -> tuple[str, str, str, str]:
    if origin.get("threadId") != thread or any(
        label in origin.get("labelIds", []) for label in ("TRASH", "SPAM")
    ):
        raise Conflict(
            "Le mail d’origine n’est plus disponible dans la conversation Gmail attendue."
        )
    headers = {}
    for header in (origin.get("payload") or {}).get("headers", []):
        name, value = header.get("name"), header.get("value")
        if isinstance(name, str) and isinstance(value, str):
            headers.setdefault(name.lower(), []).append(value)
    for name in ("reply-to", "from", "message-id", "subject"):
        if len(headers.get(name, [])) > 1:
            raise Conflict("Les en-têtes du mail d’origine sont ambigus.")
    parent = headers.get("message-id", [""])[0].strip()
    if not MESSAGE_ID.fullmatch(parent):
        raise Conflict(
            "L’identifiant du mail d’origine est indisponible pour répondre dans Gmail."
        )
    subject = headers.get("subject", [""])[0]
    if any(char in subject for char in "\r\n\x00"):
        raise Conflict("L’objet du mail d’origine est invalide.")
    recipient = single_address(headers.get("reply-to", headers.get("from", [""]))[0])
    refs = MESSAGE_ID.findall(" ".join(headers.get("references", [])))[-20:]
    return (
        recipient,
        subject,
        parent,
        " ".join([*dict.fromkeys(ref for ref in refs if ref != parent), parent]),
    )


class GmailDelivery:
    def __init__(self, repo: HistoryRepository, http: httpx.Client) -> None:
        self.repo = repo
        self.db = repo.db
        self.http = http

    def context(self, draft_id: str) -> tuple[DraftResponse, Message, GmailSyncState]:
        with self.db.sessions() as session:
            draft = self.repo.get(session, DraftResponse, draft_id)
            if draft.state != "approved":
                raise Conflict("Valide d’abord la version à envoyer.")
            message = self.repo.get(session, Message, draft.message_id)
            source = self.repo.get(session, ConnectedSource, message.source_id)
            if source.kind != "gmail" or not source.enabled:
                raise Conflict("Le compte Gmail du mail d’origine doit être actif.")
            state = session.scalar(
                self.repo.owned(GmailSyncState).where(
                    GmailSyncState.source_id == source.id
                )
            )
            if (
                state is None
                or state.oauth_ciphertext is None
                or not message.conversation_ref
            ):
                raise Conflict(
                    "La connexion Gmail ou la conversation d’origine est indisponible."
                )
            return draft, message, state

    def save_grant(self, state: GmailSyncState, ciphertext: bytes | None) -> bool:
        with self.db.sessions.begin() as session:
            saved = session.scalar(
                update(GmailSyncState)
                .where(
                    GmailSyncState.id == state.id,
                    GmailSyncState.user_id == self.repo.user_id,
                    GmailSyncState.oauth_ciphertext.is_not(None),
                    GmailSyncState.send_oauth_ciphertext == state.send_oauth_ciphertext,
                    select(ConnectedSource.id)
                    .where(
                        ConnectedSource.id == state.source_id,
                        ConnectedSource.enabled.is_(True),
                    )
                    .exists(),
                )
                .values(send_oauth_ciphertext=ciphertext)
                .returning(GmailSyncState.id)
            )
            return saved is not None

    def authorize(self, draft_id: str) -> None:
        _, _, state = self.context(draft_id)
        if not consent_lock.acquire(blocking=False):
            raise Conflict("Une autorisation Google est déjà en cours.")
        try:
            account = GmailAccount.unseal(self.db, state.oauth_ciphertext)
            code, verifier, redirect = await_google_consent(
                account.config, account.email, scopes=SEND_SCOPES
            )
            tokens = get_tokens(
                self.http,
                account.config,
                code=code,
                verifier=verifier,
                redirect=redirect,
                scopes=SEND_SCOPES,
            )
            try:
                response = self.http.get(
                    USERINFO_URL,
                    headers={"Authorization": f"Bearer {tokens.access_token}"},
                    follow_redirects=False,
                )
                response.raise_for_status()
                identity = response.json()
            except (httpx.HTTPError, ValueError):
                raise GmailError(
                    "Google n’a pas pu confirmer le compte autorisé pour l’envoi."
                ) from None
            if (
                not isinstance(identity, dict)
                or identity.get("email_verified") is not True
                or str(identity.get("email", "")).casefold() != account.email
            ):
                raise GmailAuthRequired(
                    "Sélectionne le même compte Gmail que celui du mail d’origine."
                )
            if not self.save_grant(
                state, replace(account, tokens=tokens).seal(self.db)
            ):
                raise Conflict("La connexion Gmail a changé pendant l’autorisation.")
        finally:
            consent_lock.release()

    def original(
        self, message: Message, state: GmailSyncState
    ) -> tuple[str, str, str, str]:
        account = GmailAccount.unseal(self.db, state.oauth_ciphertext)
        store = GmailStore(self.db, self.repo.user_id, state.source_id)
        client = GmailClient(
            self.http,
            account.config,
            account.tokens,
            on_refresh=lambda tokens: store.replace_download_credentials(
                state.oauth_ciphertext, replace(account, tokens=tokens)
            ),
        )
        fields = ("Reply-To", "From", "Subject", "Message-ID", "References")
        origin = client.get(
            f"messages/{identifier(message.remote_id)}",
            params=[
                ("format", "metadata"),
                *(("metadataHeaders", field) for field in fields),
            ],
            maximum=128 * 1024,
        )
        return reply_headers(origin, message.conversation_ref)

    def receipt(self, draft: DraftResponse) -> SendRequest | None:
        with self.db.sessions() as session:
            return session.scalar(
                self.repo.owned(SendRequest).where(
                    SendRequest.draft_id == draft.id,
                    SendRequest.draft_version == draft.version,
                )
            )

    def delivery_view(self, row: SendRequest) -> DraftDelivery:
        state = row.state
        if state == "sending" and utcnow() - row.approved_at > timedelta(minutes=2):
            state = "unknown"
        return DraftDelivery(
            state=state, recipient=self.db.decrypt(row.recipient_ciphertext)
        )

    def preview(self, draft_id: str) -> DraftDelivery:
        draft, message, state = self.context(draft_id)
        row = self.receipt(draft)
        if row is not None and row.state in {"sending", "unknown", "sent"}:
            return self.delivery_view(row)
        if not state.send_oauth_ciphertext:
            return DraftDelivery(state="authorization_required")
        account = GmailAccount.unseal(self.db, state.send_oauth_ciphertext)
        recipient, _, _, _ = self.original(message, state)
        return DraftDelivery(
            state="failed" if row and row.state == "failed" else "ready",
            recipient=recipient,
            sender=account.email,
        )

    def access_token(self, state: GmailSyncState) -> GmailAccount:
        if not state.send_oauth_ciphertext:
            raise GmailAuthRequired("Autorise d’abord l’envoi Gmail.")
        account = GmailAccount.unseal(self.db, state.send_oauth_ciphertext)
        if account.tokens.expires_at > time() + 30:
            return account
        try:
            tokens = get_tokens(
                self.http,
                account.config,
                refresh_token=account.tokens.refresh_token,
                scopes=SEND_SCOPES,
            )
        except GmailAuthRequired:
            self.save_grant(state, None)
            raise
        refreshed = replace(account, tokens=tokens)
        ciphertext = refreshed.seal(self.db)
        if not self.save_grant(state, ciphertext):
            raise Conflict("L’autorisation Gmail a changé. Actualise le brouillon.")
        state.send_oauth_ciphertext = ciphertext
        return refreshed

    def claim(
        self,
        draft: DraftResponse,
        state: GmailSyncState,
        message: Message,
        recipient: str,
    ) -> str | None:
        with self.db.sessions.begin() as session:
            approved = session.scalar(
                update(DraftResponse)
                .where(
                    DraftResponse.id == draft.id,
                    DraftResponse.user_id == self.repo.user_id,
                    DraftResponse.version == draft.version,
                    DraftResponse.state == "approved",
                    select(GmailSyncState.id)
                    .join(
                        ConnectedSource, ConnectedSource.id == GmailSyncState.source_id
                    )
                    .where(
                        GmailSyncState.id == state.id,
                        GmailSyncState.send_oauth_ciphertext
                        == state.send_oauth_ciphertext,
                        GmailSyncState.oauth_ciphertext.is_not(None),
                        ConnectedSource.enabled.is_(True),
                    )
                    .exists(),
                )
                .values(version=DraftResponse.version)
                .returning(DraftResponse.id)
            )
            if approved is None:
                raise Conflict(
                    "Le brouillon ou l’autorisation a changé. Actualise avant d’envoyer."
                )
            now = utcnow()
            action = insert(SendRequest).values(
                user_id=self.repo.user_id,
                source_id=state.source_id,
                draft_id=draft.id,
                draft_version=draft.version,
                approved_at=now,
                state="sending",
                conversation_ref=message.conversation_ref,
                recipient_ciphertext=self.db.encrypt(recipient),
                body_ciphertext=draft.body_ciphertext,
            )
            receipt_id = session.scalar(
                action.on_conflict_do_update(
                    index_elements=[
                        SendRequest.user_id,
                        SendRequest.draft_id,
                        SendRequest.draft_version,
                    ],
                    set_={
                        "state": "sending",
                        "approved_at": now,
                        "recipient_ciphertext": action.excluded.recipient_ciphertext,
                    },
                    where=SendRequest.state.in_(("failed", "approved")),
                ).returning(SendRequest.id)
            )
            if receipt_id is not None:
                self.repo.audit(session, "gmail.send_confirmed", receipt_id)
            return receipt_id

    def send(self, draft_id: str, command: DraftSend) -> DraftDelivery:
        draft, message, state = self.context(draft_id)
        if draft.version != command.version:
            raise Conflict(
                "Recharge la version validée du brouillon avant de l’envoyer."
            )
        previous = self.receipt(draft)
        if previous is not None and previous.state in {"sending", "unknown", "sent"}:
            return self.delivery_view(previous)
        recipient, subject, parent, references = self.original(message, state)
        if recipient != command.recipient:
            raise Conflict(
                "Le destinataire a changé. Actualise le brouillon avant d’envoyer."
            )
        account = self.access_token(state)
        reply = EmailMessage(policy=SMTP)
        reply["To"], reply["From"], reply["Subject"] = (
            recipient,
            single_address(account.email),
            subject,
        )
        reply["In-Reply-To"], reply["References"] = parent, references
        reply.set_content(self.db.decrypt(draft.body_ciphertext))
        raw = base64.urlsafe_b64encode(reply.as_bytes()).decode("ascii")
        receipt_id = self.claim(draft, state, message, recipient)
        if receipt_id is None:
            return self.delivery_view(self.receipt(draft))

        result, remote_id = "unknown", None
        try:
            response = self.http.post(
                f"{API_URL}/messages/send",
                json={"raw": raw, "threadId": message.conversation_ref},
                headers={"Authorization": f"Bearer {account.tokens.access_token}"},
                follow_redirects=False,
            )
            if response.is_success:
                remote_id = identifier(response.json()["id"])
                result = "sent" if len(remote_id) <= 200 else "unknown"
            elif response.status_code in {400, 401, 403, 404, 413, 422, 429}:
                result = "failed"
                if response.status_code == 401:
                    self.save_grant(state, None)
        except (httpx.HTTPError, GmailError, KeyError, TypeError, ValueError):
            pass
        with self.db.sessions.begin() as session:
            receipt = self.repo.get(session, SendRequest, receipt_id)
            receipt.state = result
            receipt.remote_message_id = remote_id if result == "sent" else None
            self.repo.audit(session, f"gmail.send_{result}", receipt_id)
            return self.delivery_view(receipt)
