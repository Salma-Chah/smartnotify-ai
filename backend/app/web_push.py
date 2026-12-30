"""Owner-bound Web Push subscriptions, SSRF validation, and idempotent push outbox (simulated by default)."""

from __future__ import annotations

import base64
import ipaddress
import json
import os
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from secrets import token_hex
from time import time
from typing import Literal, Protocol
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from app.db import HistoryDatabase
from app.history import Conflict, HistoryRepository, NotFound
from app.models import Preference, Reminder, Task, utcnow

PREF_PUSH_SUBS = "push.subscriptions"
PREF_PUSH_OUTBOX = "push.outbox"
PREF_PUSH_SETTINGS = "push.settings"

ALLOWED_PUSH_SUFFIXES = (
    ".push.services.mozilla.com",
    "fcm.googleapis.com",
    ".push.apple.com",
    ".notify.windows.com",
)


class PushTransport(Protocol):
    def send(self, endpoint: str, payload: dict) -> Literal["accepted", "expired", "retry", "unknown"]: ...


@dataclass(frozen=True)
class SimulatedPushTransport:
    """Default non-live push transport for deterministic tests and local dev."""

    outcome: Literal["accepted", "expired", "retry", "unknown"] = "accepted"
    sent: list[dict] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.sent is None:
            object.__setattr__(self, "sent", [])

    def send(
        self, endpoint: str, payload: dict
    ) -> Literal["accepted", "expired", "retry", "unknown"]:
        self.sent.append({"endpoint": endpoint, "payload": payload})
        return self.outcome


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def build_vapid_jwt(
    *,
    audience: str,
    subject: str,
    private_key_pem: bytes,
    exp_seconds: int = 3600,
) -> str:
    """Sign an RFC 8292 VAPID ES256 JWT using cryptography (zero extra deps)."""
    key = serialization.load_pem_private_key(private_key_pem, password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise TypeError("Clé privée VAPID EC P-256 requise.")
    header = _b64url(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    claims = _b64url(
        json.dumps(
            {"aud": audience, "exp": int(time()) + exp_seconds, "sub": subject},
            separators=(",", ":"),
        ).encode()
    )
    signing_input = f"{header}.{claims}".encode("ascii")
    der_sig = key.sign(signing_input, ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der_sig)
    raw_sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return f"{header}.{claims}.{_b64url(raw_sig)}"


class VapidPushTransport:
    """Real RFC 8030 / RFC 8292 Web Push transport (empty privacy-preserving wake-up signal).

    Disabled by default unless SMARTNOTIFY_WEB_PUSH_LIVE=1 and VAPID credentials are configured.
    Sends zero private payload bytes over third-party push relays.
    """

    def __init__(
        self,
        *,
        vapid_public_key: str,
        vapid_private_key_pem: bytes,
        subject: str,
        http: httpx.Client | None = None,
        allow_test_host: bool = False,
    ) -> None:
        self.vapid_public_key = vapid_public_key.strip()
        self.vapid_private_key_pem = vapid_private_key_pem
        self.subject = subject.strip()
        self._http = http
        self.allow_test_host = allow_test_host

    @classmethod
    def from_env(cls) -> VapidPushTransport | None:
        if os.getenv("SMARTNOTIFY_WEB_PUSH_LIVE", "").strip() != "1":
            return None
        pub = os.getenv("SMARTNOTIFY_VAPID_PUBLIC_KEY", "").strip()
        priv = os.getenv("SMARTNOTIFY_VAPID_PRIVATE_KEY_PEM", "").strip()
        subj = os.getenv("SMARTNOTIFY_VAPID_SUBJECT", "").strip()
        if not (pub and priv and subj):
            return None
        return cls(
            vapid_public_key=pub,
            vapid_private_key_pem=priv.replace("\\n", "\n").encode("utf-8"),
            subject=subj,
        )

    def send(
        self, endpoint: str, payload: dict
    ) -> Literal["accepted", "expired", "retry", "unknown"]:
        clean = validate_push_endpoint(endpoint, allow_test_host=self.allow_test_host)
        parsed = urlsplit(clean)
        audience = f"{parsed.scheme}://{parsed.netloc}"
        jwt_token = build_vapid_jwt(
            audience=audience,
            subject=self.subject,
            private_key_pem=self.vapid_private_key_pem,
        )
        headers = {
            "TTL": "300",
            "Urgency": "high",
            "Authorization": f"vapid t={jwt_token}, k={self.vapid_public_key}",
        }
        try:
            if self._http is not None:
                response = self._http.post(clean, headers=headers, follow_redirects=False)
            else:
                with httpx.Client(
                    timeout=httpx.Timeout(10, connect=5),
                    trust_env=False,
                    follow_redirects=False,
                ) as client:
                    response = client.post(clean, headers=headers, follow_redirects=False)
        except httpx.HTTPError:
            return "unknown"
        if response.status_code in {200, 201, 202}:
            return "accepted"
        if response.status_code in {404, 410}:
            return "expired"
        if response.status_code in {429, 500, 502, 503, 504}:
            return "retry"
        return "unknown"


def default_push_transport() -> PushTransport:
    """Return VapidPushTransport only when explicitly enabled, else SimulatedPushTransport."""
    return VapidPushTransport.from_env() or SimulatedPushTransport()


def validate_push_endpoint(endpoint: str, *, allow_test_host: bool = False) -> str:
    """Validate Web Push endpoint URL strictly and block SSRF to private/loopback networks."""
    if not isinstance(endpoint, str) or not 12 <= len(endpoint) <= 1024:
        raise Conflict("URL de souscription Web Push invalide.")
    parsed = urlsplit(endpoint.strip())
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.port not in {None, 443}
        or parsed.username
        or parsed.password
        or parsed.fragment
    ):
        raise Conflict("Seules les URLs HTTPS standard sans identifiants sont autorisées pour Web Push.")

    host = parsed.hostname.casefold()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        raise Conflict("Adresse locale refusée pour Web Push (protection SSRF).")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise Conflict("Adresse IP privée ou réservée refusée (protection SSRF).")
    except ValueError:
        pass

    allowed = any(
        host == suffix.lstrip(".") or (suffix.startswith(".") and host.endswith(suffix))
        for suffix in ALLOWED_PUSH_SUFFIXES
    )
    if not allowed and not (allow_test_host and host == "push.test.example"):
        raise Conflict("Fournisseur Web Push non reconnu dans la liste autorisée.")
    return endpoint.strip()


def _read_json(db: HistoryDatabase, user_id: str, key: str, default):
    with db.sessions() as session:
        row = session.scalar(
            select(Preference).where(
                Preference.user_id == user_id, Preference.key == key
            )
        )
        if row is None:
            return default
        return json.loads(db.decrypt(row.value_ciphertext))


def _write_json(session, db: HistoryDatabase, user_id: str, key: str, value) -> None:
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


def list_subscriptions(repo: HistoryRepository) -> list[dict]:
    subs = _read_json(repo.db, repo.user_id, PREF_PUSH_SUBS, [])
    return [
        {
            "id": s["id"],
            "endpoint_host": urlsplit(s["endpoint"]).hostname,
            "created_at": s["created_at"],
        }
        for s in subs
    ]


def register_subscription(
    repo: HistoryRepository,
    *,
    endpoint: str,
    p256dh: str,
    auth: str,
    allow_test_host: bool = False,
) -> dict:
    clean_url = validate_push_endpoint(endpoint, allow_test_host=allow_test_host)
    if not (16 <= len(p256dh) <= 256 and 8 <= len(auth) <= 128):
        raise Conflict("Clés de souscription Web Push invalides.")
    subs = _read_json(repo.db, repo.user_id, PREF_PUSH_SUBS, [])
    sub_id = sha256(f"{repo.user_id}:{clean_url}".encode()).hexdigest()[:24]
    subs = [s for s in subs if s["id"] != sub_id][:9]
    entry = {
        "id": sub_id,
        "endpoint": clean_url,
        "p256dh": p256dh,
        "auth": auth,
        "created_at": utcnow().isoformat(),
    }
    subs.append(entry)
    with repo.db.sessions.begin() as session:
        _write_json(session, repo.db, repo.user_id, PREF_PUSH_SUBS, subs)
        repo.audit(session, "push.subscribed", sub_id)
    return {
        "id": sub_id,
        "endpoint_host": urlsplit(clean_url).hostname,
        "created_at": entry["created_at"],
        "vapid_configured": bool(os.getenv("SMARTNOTIFY_VAPID_PUBLIC_KEY")),
    }


def delete_subscription(repo: HistoryRepository, sub_id: str) -> None:
    subs = _read_json(repo.db, repo.user_id, PREF_PUSH_SUBS, [])
    remaining = [s for s in subs if s["id"] != sub_id]
    if len(remaining) == len(subs):
        raise NotFound
    with repo.db.sessions.begin() as session:
        _write_json(session, repo.db, repo.user_id, PREF_PUSH_SUBS, remaining)
        repo.audit(session, "push.unsubscribed", sub_id)


def deliver_due_push_reminders(
    db: HistoryDatabase,
    user_id: str,
    transport: PushTransport | None = None,
) -> Counter:
    """Deliver due scheduled reminders via Web Push outbox (minimal lockscreen text, idempotent)."""
    totals: Counter = Counter()
    driver = transport or default_push_transport()
    settings = _read_json(db, user_id, PREF_PUSH_SETTINGS, {"paused": False})
    if settings.get("paused"):
        return totals
    subs = _read_json(db, user_id, PREF_PUSH_SUBS, [])
    if not subs:
        return totals
    outbox: dict[str, dict] = _read_json(db, user_id, PREF_PUSH_OUTBOX, {})
    now = utcnow()

    with db.sessions() as session:
        due_rows = session.execute(
            select(Reminder, Task)
            .join(Task, Task.id == Reminder.task_id)
            .where(
                Reminder.user_id == user_id,
                Reminder.state == "scheduled",
                Reminder.fire_at <= now,
                Task.state == "open",
            )
            .limit(20)
        ).all()

    expired_ids: set[str] = set()
    changed = False
    for rem, _task in due_rows:
        dkey = rem.delivery_key or f"{rem.stable_id or rem.id}:v{rem.version}"
        prev = outbox.get(dkey)
        if prev and prev.get("state") in {"accepted", "unknown"}:
            continue
        # Minimal privacy-preserving notification — zero sensitive content on lockscreen.
        payload = {
            "title": "SmartNotify AI",
            "body": "Rappel SmartNotify à vérifier après connexion.",
            "delivery_key": dkey,
        }
        for sub in subs:
            if sub["id"] in expired_ids:
                continue
            result = driver.send(sub["endpoint"], payload)
            if result == "expired":
                expired_ids.add(sub["id"])
                totals["expired_subscription"] += 1
            else:
                outbox[dkey] = {
                    "state": result,
                    "updated_at": now.isoformat(),
                    "sub_id": sub["id"],
                }
                totals[result] += 1
                changed = True
                break

    if changed or expired_ids:
        remaining_subs = [s for s in subs if s["id"] not in expired_ids]
        with db.sessions.begin() as session:
            if expired_ids:
                _write_json(session, db, user_id, PREF_PUSH_SUBS, remaining_subs)
            if changed:
                _write_json(session, db, user_id, PREF_PUSH_OUTBOX, outbox)
            HistoryRepository(db, user_id).audit(session, "push.delivery_cycle")
    return totals


def send_test_push(
    repo: HistoryRepository, transport: PushTransport | None = None
) -> dict:
    subs = _read_json(repo.db, repo.user_id, PREF_PUSH_SUBS, [])
    if not subs:
        raise Conflict("Aucune souscription Web Push active pour ce compte.")
    driver = transport or default_push_transport()
    outcome = driver.send(
        subs[0]["endpoint"],
        {
            "title": "SmartNotify AI · Test",
            "body": "Notification simulée (sans contenu privé).",
            "nonce": token_hex(6),
        },
    )
    return {"status": outcome, "simulated": isinstance(driver, SimulatedPushTransport)}
