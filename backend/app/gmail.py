"""Gmail read-only transport and bounded MIME normalization."""

import base64
import binascii
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parseaddr
from html.parser import HTMLParser
from time import time
from urllib.parse import urlencode

import httpx

from app.connector_fields import clean_field
from app.gmail_oauth import (
    DesktopClient,
    GmailAuthRequired,
    GmailError,
    OAuthTokens,
    get_tokens,
)
from app.models import utcnow

API_URL = "https://gmail.googleapis.com/gmail/v1/users/me"
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
MAX_TEXT = 200_000
IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,2048}")


class GmailResponseTooLarge(GmailError):
    pass


def identifier(value: object) -> str:
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise GmailError("Identifiant Gmail invalide.")
    return value


def history_id(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,24}", value):
        raise GmailError("Curseur Gmail indisponible.")
    return value


class GmailClient:
    def __init__(
        self,
        http: httpx.Client,
        config: DesktopClient,
        tokens: OAuthTokens,
        *,
        on_refresh: Callable[[OAuthTokens], None] | None = None,
    ) -> None:
        self.http = http
        self.config = config
        self.tokens = tokens
        self._on_refresh = on_refresh

    def _renew(self) -> None:
        self.tokens = get_tokens(
            self.http, self.config, refresh_token=self.tokens.refresh_token
        )
        if self._on_refresh is not None:
            self._on_refresh(self.tokens)

    def get(self, path: str, *, params=None, maximum: int = 4 * 1024 * 1024) -> dict:
        if not self.tokens.access_token or self.tokens.expires_at <= time() + 30:
            self._renew()
        try:
            return self._read(path, params=params, maximum=maximum)
        except GmailAuthRequired as error:
            if error.status != 401:
                raise
            self._renew()
            return self._read(path, params=params, maximum=maximum)

    def _read(self, path: str, *, params, maximum: int) -> dict:
        try:
            with self.http.stream(
                "GET",
                f"{API_URL}/{path}",
                params=params,
                follow_redirects=False,
                headers={
                    "Authorization": f"Bearer {self.tokens.access_token}",
                    "Accept-Encoding": "identity",
                },
            ) as response:
                if (
                    response.headers.get("Content-Encoding", "identity").lower()
                    != "identity"
                ):
                    raise GmailError("Format de transfert Gmail inattendu.")
                result = bytearray()
                limit = maximum if response.is_success else 16 * 1024
                for chunk in response.iter_raw(chunk_size=64 * 1024):
                    if len(result) + len(chunk) > limit:
                        if response.is_success:
                            raise GmailResponseTooLarge(
                                "La réponse Gmail dépasse la limite d’import."
                            )
                        break
                    result.extend(chunk)
                try:
                    data = json.loads(result)
                except ValueError:
                    data = None
                if not response.is_success:
                    self._raise_status(response, data)
                if not isinstance(data, dict):
                    raise GmailError("Réponse Gmail illisible.")
                return data
        except httpx.TransportError:
            raise GmailError("Gmail est momentanément inaccessible.") from None

    @staticmethod
    def _raise_status(response: httpx.Response, data: object) -> None:
        status = response.status_code
        retry = response.headers.get("Retry-After", "")
        delay = min(3600, int(retry)) if re.fullmatch(r"[0-9]{1,8}", retry) else None
        details = data.get("error") if isinstance(data, dict) else None
        errors = details.get("errors", []) if isinstance(details, dict) else []
        reasons = (
            {item.get("reason") for item in errors if isinstance(item, dict)}
            if isinstance(errors, list)
            else set()
        )
        if status == 429 or (
            status == 403
            and reasons
            & {"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded"}
        ):
            raise GmailError(
                "Gmail limite temporairement les importations.",
                status=429,
                retry_after=delay,
            )
        if status in {401, 403}:
            raise GmailAuthRequired(
                "Gmail demande une nouvelle autorisation ou l’accès a été refusé.",
                status=status,
            )
        raise GmailError(
            "Gmail n’a pas fourni la ressource demandée.",
            status=status,
            retry_after=delay,
        )

    def profile(self) -> tuple[str, str]:
        response = self.get("profile")
        address = response.get("emailAddress")
        if (
            not isinstance(address, str)
            or not 3 <= len(address) <= 254
            or "@" not in address
        ):
            raise GmailError("Google n’a pas confirmé l’identité du compte Gmail.")
        return address.casefold(), history_id(response.get("historyId"))

    def message(self, message_id: str) -> dict:
        route = f"messages/{identifier(message_id)}"
        try:
            return self.get(route, params={"format": "full"})
        except GmailResponseTooLarge:
            return self.get(
                route,
                params=[
                    ("format", "metadata"),
                    ("metadataHeaders", "Subject"),
                    ("metadataHeaders", "From"),
                    ("metadataHeaders", "Authentication-Results"),
                    ("metadataHeaders", "X-LinkedIn-Template"),
                ],
            )

    def attachment(self, message_id: str, attachment_id: str, size: int) -> bytes:
        if not 0 <= size <= MAX_ATTACHMENT_BYTES:
            raise GmailResponseTooLarge("Pièce jointe Gmail trop volumineuse.")
        payload = self.get(
            f"messages/{identifier(message_id)}/attachments/{identifier(attachment_id)}",
            maximum=4 * MAX_ATTACHMENT_BYTES // 3 + 4096,
        )
        data = decode_part(payload.get("data"), maximum=MAX_ATTACHMENT_BYTES)
        if data is None or len(data) != size or payload.get("size") != size:
            raise GmailError("Pièce jointe Gmail illisible ou modifiée.")
        return data


class MailText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden: list[str] = []
        self.links: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template", "head"}:
            self.hidden.append(tag)
        elif not self.hidden and tag in {"p", "div", "br", "li", "tr", "blockquote"}:
            self.parts.append("\n")
        elif not self.hidden and tag == "a" and len(self.links) < 100:
            href = dict(attrs).get("href")
            if href is not None:
                self.links.append(href)

    def handle_endtag(self, tag):
        if self.hidden and tag == self.hidden[-1]:
            self.hidden.pop()
        elif not self.hidden and tag in {"p", "div", "li", "tr", "blockquote"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def decode_part(value: object, *, maximum: int) -> bytes | None:
    if not isinstance(value, str) or len(value) > 4 * ((maximum + 2) // 3):
        return None
    try:
        result = base64.b64decode(
            value + "=" * (-len(value) % 4), altchars=b"-_", validate=True
        )
    except (binascii.Error, ValueError):
        return None
    return result if len(result) <= maximum else None


@dataclass(frozen=True)
class GmailPart:
    remote_id: str
    filename: str
    media_type: str
    size: int


@dataclass(frozen=True)
class NormalizedMail:
    remote_id: str
    thread_id: str
    subject: str | None
    sender: str | None
    received_at: datetime
    text: str | None
    content_state: str
    origin_url: str
    attachments: tuple[GmailPart, ...]
    authentication: str | None
    links: tuple[str, ...] = ()
    linkedin_template: str | None = None
    automated: bool = False


def normalize_message(raw: dict, email: str) -> NormalizedMail | None:
    labels = raw.get("labelIds", [])
    if "INBOX" not in labels or any(
        label in labels for label in ("TRASH", "SPAM", "DRAFT")
    ):
        return None
    remote_id, thread_id = identifier(raw.get("id")), identifier(raw.get("threadId"))
    if len(remote_id) > 200 or len(thread_id) > 200:
        raise GmailError("Identifiants du message Gmail trop longs.")
    received = raw.get("internalDate", "")
    received_at = (
        datetime.fromtimestamp(int(received) / 1000, UTC)
        if isinstance(received, str) and re.fullmatch(r"[0-9]{1,14}", received)
        else utcnow()
    )
    payload = raw.get("payload") or {}
    headers = {}
    for header in payload.get("headers", []):
        name = header.get("name")
        if isinstance(name, str):
            headers.setdefault(name.casefold(), clean_field(header.get("value"), 4096))

    if (
        "SENT" in labels
        and headers.get("x-smartnotify-reminder") == "1"
        and parseaddr(headers.get("from") or "")[1].casefold() == email.casefold()
    ):
        return None

    plain, html, attachments, links = [], [], [], []
    stack = [payload]
    for _ in range(256):
        if not stack:
            break
        part = stack.pop()
        mime = part.get("mimeType", "")
        body = part.get("body") or {}
        filename = clean_field(part.get("filename"), 300)
        size = body.get("size")
        remote = body.get("attachmentId")
        if (
            filename
            and isinstance(remote, str)
            and IDENTIFIER.fullmatch(remote)
            and type(size) is int
            and size >= 0
        ):
            attachments.append(
                GmailPart(
                    remote,
                    filename,
                    clean_field(mime, 128) or "application/octet-stream",
                    size,
                )
            )
        if (
            filename
            or mime == "message/rfc822"
            or mime == "multipart/related"
            and not part.get("parts")
        ):
            continue
        stack.extend(reversed(part.get("parts") or []))
        if mime in {"text/plain", "text/html"}:
            data = decode_part(body.get("data"), maximum=2 * 1024 * 1024)
            if data is not None:
                value = data.decode("utf-8", errors="replace")
                if mime == "text/plain":
                    plain.append(value)
                else:
                    reader = MailText()
                    reader.feed(value)
                    reader.close()
                    html.append("".join(reader.parts))
                    links.extend(reader.links[: max(0, 100 - len(links))])

    full_text = "\n".join(plain).strip() or "\n".join(html).strip()
    body_text = clean_field(full_text, MAX_TEXT)
    snippet = clean_field(raw.get("snippet"), MAX_TEXT)
    state = (
        "content_available"
        if body_text is not None and len(full_text) <= MAX_TEXT and not stack
        else "partial"
        if body_text is not None or snippet is not None
        else "missing"
    )
    return NormalizedMail(
        remote_id,
        thread_id,
        clean_field(headers.get("subject"), 300),
        clean_field(headers.get("from"), 300),
        received_at,
        body_text or snippet,
        state,
        f"https://mail.google.com/mail/?{urlencode({'authuser': email})}#all/{thread_id}",
        tuple(attachments),
        headers.get("authentication-results"),
        tuple(links),
        clean_field(headers.get("x-linkedin-template"), 80),
        automated=bool(
            headers.get("list-id")
            or headers.get("list-unsubscribe")
            or (headers.get("auto-submitted") or "no").casefold() != "no"
            or (headers.get("precedence") or "").casefold() in {"bulk", "list", "junk"}
        ),
    )
