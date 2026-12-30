"""Inbound WhatsApp Business Cloud API messages and authorized media."""

import base64
import json
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from hmac import compare_digest
from hmac import new as hmac_new
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from app.connector_fields import clean_field
from app.db import HistoryDatabase
from app.history import HistoryRepository, NotFound
from app.jobs import enqueue
from app.models import Attachment, ConnectedSource, ImportedMessageInfo, Message, User

MEDIA_TYPES = {"audio", "image", "video", "document", "sticker"}
MEDIA_MAX = 10 * 1024 * 1024


class WhatsAppError(RuntimeError):
    def __init__(self, message: str, status: int = 502) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class WhatsAppSettings:
    owner: str
    business_id: str
    phone_id: str
    app_secret: str = field(repr=False)
    verify_token: str = field(repr=False)
    graph_version: str = ""
    media_token: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        if (
            not re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,63}", self.owner)
            or not all(
                re.fullmatch(r"[0-9]{1,30}", value)
                for value in (self.business_id, self.phone_id)
            )
            or not 16 <= len(self.app_secret) <= 256
            or not 16 <= len(self.verify_token) <= 256
        ):
            raise ValueError("Configuration du webhook WhatsApp Business invalide.")
        if self.media_token and not re.fullmatch(
            r"v[0-9]{1,3}\.[0-9]{1,2}", self.graph_version
        ):
            raise ValueError(
                "Choisis une version Graph prise en charge pour le téléchargement WhatsApp."
            )

    @classmethod
    def from_env(cls) -> "WhatsAppSettings | None":
        values = [
            os.getenv(f"SMARTNOTIFY_WA_{name}", "").strip()
            for name in (
                "OWNER",
                "BUSINESS_ID",
                "PHONE_ID",
                "APP_SECRET",
                "VERIFY_TOKEN",
                "GRAPH_VERSION",
                "MEDIA_TOKEN",
            )
        ]
        return cls(*values) if any(values) else None


def valid_signature(raw: bytes, signature: str, secret: str) -> bool:
    if not re.fullmatch(r"sha256=[a-fA-F0-9]{64}", signature):
        return False
    expected = hmac_new(secret.encode(), raw, sha256).hexdigest()
    return compare_digest(signature[7:].lower(), expected)


@dataclass(frozen=True)
class BusinessMessage:
    remote_id: str
    sender: str
    received_at: datetime
    kind: str
    text: str | None
    media_id: str | None
    media_type: str | None
    filename: str | None


def dict_list(value):
    return (
        (item for item in value if isinstance(item, dict))
        if isinstance(value, list)
        else iter(())
    )


def normalize_event(payload: object, config: WhatsAppSettings):
    if (
        not isinstance(payload, dict)
        or payload.get("object") != "whatsapp_business_account"
    ):
        return
    for entry in dict_list(payload.get("entry")):
        if entry.get("id") != config.business_id:
            continue
        for change in dict_list(entry.get("changes")):
            value = change.get("value")
            if change.get("field") != "messages" or not isinstance(value, dict):
                continue
            metadata = value.get("metadata")
            if (
                not isinstance(metadata, dict)
                or metadata.get("phone_number_id") != config.phone_id
            ):
                continue
            for incoming in dict_list(value.get("messages")):
                remote, sent = (incoming.get(key) for key in ("id", "timestamp"))
                sender = incoming.get("from_user_id") or incoming.get("from")
                if (
                    not isinstance(remote, str)
                    or not re.fullmatch(r"wamid\.[A-Za-z0-9_+/=.-]{1,194}", remote)
                    or not isinstance(sender, str)
                    or not re.fullmatch(r"[A-Za-z0-9_.:+-]{1,128}", sender)
                    or not isinstance(sent, str)
                    or not re.fullmatch(r"[0-9]{1,11}", sent)
                ):
                    continue
                kind = incoming.get("type")
                if not isinstance(kind, str):
                    continue
                content = incoming.get(kind)
                if not isinstance(content, dict):
                    continue
                when = datetime.fromtimestamp(int(sent), tz=UTC)
                if kind == "text":
                    text = clean_field(content.get("body"), 200_000)
                    if text:
                        yield BusinessMessage(
                            remote, sender, when, "text", text, None, None, None
                        )
                elif kind in MEDIA_TYPES:
                    media = content.get("id")
                    if isinstance(media, str) and re.fullmatch(r"[0-9]{1,30}", media):
                        yield BusinessMessage(
                            remote,
                            sender,
                            when,
                            "voice" if kind == "audio" else "notification",
                            clean_field(content.get("caption"), 200_000),
                            media,
                            clean_field(content.get("mime_type"), 128),
                            clean_field(content.get("filename"), 300),
                        )


def import_business_messages(
    db: HistoryDatabase, config: WhatsAppSettings, payload: object
) -> int:
    messages = tuple(normalize_event(payload, config))
    if not messages:
        return 0
    ref = sha256(f"{config.business_id}:{config.phone_id}".encode()).hexdigest()
    imported = 0
    with db.sessions.begin() as session:
        owner = session.scalar(select(User.id).where(User.username == config.owner))
        if owner is None:
            raise WhatsAppError("Compte SmartNotify destinataire indisponible.", 503)
        repo = HistoryRepository(db, owner)
        source = insert(ConnectedSource).values(
            user_id=owner,
            kind="whatsapp_business",
            account_ref=ref,
            label_ciphertext=db.encrypt("WhatsApp Business"),
            enabled=True,
        )
        session.execute(
            source.on_conflict_do_nothing(
                index_elements=[
                    ConnectedSource.user_id,
                    ConnectedSource.kind,
                    ConnectedSource.account_ref,
                ]
            )
        )
        source_id = session.scalar(
            repo.owned(ConnectedSource)
            .with_only_columns(ConnectedSource.id)
            .where(
                ConnectedSource.kind == "whatsapp_business",
                ConnectedSource.account_ref == ref,
                ConnectedSource.enabled.is_(True),
            )
        )
        if source_id is None:
            raise WhatsAppError("Source WhatsApp Business désactivée.", 403)
        for item in messages:
            local_id = session.scalar(
                insert(Message)
                .values(
                    user_id=owner,
                    source_id=source_id,
                    remote_id=item.remote_id,
                    kind=item.kind,
                    received_at=item.received_at,
                    conversation_ref=sha256(
                        f"{ref}:{item.sender}".encode()
                    ).hexdigest(),
                    content_ciphertext=db.encrypt(item.text) if item.text else None,
                    content_state="partial"
                    if item.media_id and item.text
                    else "content_available"
                    if item.text
                    else "missing",
                )
                .on_conflict_do_nothing(
                    index_elements=[Message.source_id, Message.remote_id]
                )
                .returning(Message.id)
            )
            if local_id is None:
                continue
            details = {"sender": item.sender}
            if item.media_id:
                attachment = Attachment(
                    user_id=owner,
                    message_id=local_id,
                    filename_ciphertext=db.encrypt(item.filename)
                    if item.filename
                    else None,
                    media_type=item.media_type or "application/octet-stream",
                    size_bytes=0,
                )
                session.add(attachment)
                session.flush()
                details["whatsapp_parts"] = {attachment.id: item.media_id}
            session.add(
                ImportedMessageInfo(
                    user_id=owner,
                    message_id=local_id,
                    details_ciphertext=db.encrypt(json.dumps(details)),
                )
            )
            if item.media_id:
                enqueue(
                    session, user_id=owner, message_id=local_id, kind="extract_media"
                )
            if item.text:
                enqueue(
                    session, user_id=owner, message_id=local_id, kind="classify_message"
                )
            repo.audit(session, "whatsapp.message_imported", local_id)
            imported += 1
    return imported


def business_media_id(
    repo: HistoryRepository,
    config: WhatsAppSettings,
    message_id: str,
    attachment_id: str,
) -> str:
    ref = sha256(f"{config.business_id}:{config.phone_id}".encode()).hexdigest()
    with repo.db.sessions() as session:
        if (
            session.scalar(select(User.id).where(User.username == config.owner))
            != repo.user_id
        ):
            raise NotFound
        message = repo.get(session, Message, message_id)
        source = repo.get(session, ConnectedSource, message.source_id)
        attachment = repo.get(session, Attachment, attachment_id)
        if (
            source.kind != "whatsapp_business"
            or source.account_ref != ref
            or not source.enabled
            or attachment.message_id != message.id
        ):
            raise NotFound
        details = session.scalar(
            repo.owned(ImportedMessageInfo).where(
                ImportedMessageInfo.message_id == message.id
            )
        )
        if details is None:
            raise NotFound
        remote = (
            json.loads(repo.db.decrypt(details.details_ciphertext))
            .get("whatsapp_parts", {})
            .get(attachment_id)
        )
        if not isinstance(remote, str) or not re.fullmatch(r"[0-9]{1,30}", remote):
            raise NotFound
        return remote


def _read_media_response(
    client: httpx.Client, url: str, token: str, maximum: int, *, params=None
) -> bytes:
    try:
        with client.stream(
            "GET",
            url,
            params=params,
            follow_redirects=False,
            headers={"Authorization": f"Bearer {token}", "Accept-Encoding": "identity"},
        ) as response:
            if (
                not response.is_success
                or response.headers.get("Content-Encoding", "identity").lower()
                != "identity"
            ):
                status = (
                    response.status_code if response.status_code in {404, 429} else 502
                )
                raise WhatsAppError("Média WhatsApp indisponible chez Meta.", status)
            output = bytearray()
            for chunk in response.iter_raw(chunk_size=64 * 1024):
                if len(output) + len(chunk) > maximum:
                    raise WhatsAppError(
                        "Le média WhatsApp dépasse la limite de téléchargement.", 413
                    )
                output.extend(chunk)
            return bytes(output)
    except httpx.TransportError:
        raise WhatsAppError("Le service média de Meta est indisponible.") from None


def fetch_business_media(
    client: httpx.Client, config: WhatsAppSettings, media: str
) -> bytes:
    if not config.media_token:
        raise WhatsAppError(
            "Le téléchargement WhatsApp requiert la configuration média Meta.", 409
        )
    if not re.fullmatch(r"[0-9]{1,30}", media):
        raise NotFound
    metadata = _read_media_response(
        client,
        f"https://graph.facebook.com/{config.graph_version}/{media}",
        config.media_token,
        64 * 1024,
        params={"phone_number_id": config.phone_id},
    )
    try:
        value = json.loads(metadata)
        url = urlsplit(value["url"])
        size = value["file_size"]
        if isinstance(size, str) and re.fullmatch(r"[0-9]{1,20}", size):
            size = int(size)
        expected = value["sha256"]
        if re.fullmatch(r"[a-fA-F0-9]{64}", expected):
            digest = bytes.fromhex(expected)
        else:
            digest = base64.b64decode(expected, validate=True)
        if (
            url.scheme != "https"
            or url.hostname != "lookaside.fbsbx.com"
            or url.port not in {None, 443}
            or url.username
            or url.password
            or type(size) is not int
            or size <= 0
            or len(digest) != 32
        ):
            raise ValueError
    except (AttributeError, KeyError, ValueError, TypeError):
        raise WhatsAppError("Adresse ou métadonnées média refusées.") from None
    if size > MEDIA_MAX:
        raise WhatsAppError(
            "Le média WhatsApp dépasse la limite de téléchargement.", 413
        )
    content = _read_media_response(client, url.geturl(), config.media_token, size)
    if len(content) != size:
        raise WhatsAppError("Taille du média WhatsApp incohérente.")
    if not compare_digest(sha256(content).digest(), digest):
        raise WhatsAppError("Intégrité du média WhatsApp non vérifiée.")
    return content
