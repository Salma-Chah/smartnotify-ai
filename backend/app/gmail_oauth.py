"""Local Google desktop OAuth, with separate permissions for reading and sending."""

import base64
import json
import os
import re
import webbrowser
from dataclasses import dataclass, field
from hashlib import sha256
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from secrets import token_urlsafe
from time import monotonic, time
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
EMAIL_SCOPE = "https://www.googleapis.com/auth/userinfo.email"
SEND_SCOPES = (GMAIL_SEND_SCOPE, "openid", EMAIL_SCOPE)
AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"


class GmailError(RuntimeError):
    def __init__(
        self, message: str, *, status: int = 0, retry_after: int | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


class GmailAuthRequired(GmailError):
    pass


@dataclass(frozen=True)
class DesktopClient:
    client_id: str
    client_secret: str = field(repr=False)

    @classmethod
    def from_file(cls, path: Path) -> "DesktopClient":
        try:
            with path.open("rb") as file:
                content = file.read(64 * 1024 + 1)
            if len(content) > 64 * 1024:
                raise ValueError
            installed = json.loads(content)["installed"]
            client_id, secret = installed["client_id"], installed["client_secret"]
            if not isinstance(client_id, str) or not re.fullmatch(
                r"[A-Za-z0-9_-]+\.apps\.googleusercontent\.com", client_id
            ):
                raise ValueError
            if not isinstance(secret, str) or not 1 <= len(secret) <= 256:
                raise ValueError
            return cls(client_id, secret)
        except (OSError, ValueError, KeyError, TypeError):
            raise GmailError(
                "Choisis le fichier JSON d’un client OAuth Google de type application de bureau."
            ) from None


@dataclass(frozen=True)
class OAuthTokens:
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    expires_at: int


@dataclass(frozen=True)
class WebOAuthClient:
    """Reusable Google OAuth web client config (for future hosted/mobile flows)."""

    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str

    def __post_init__(self) -> None:
        parsed = urlsplit(self.redirect_uri)
        is_loopback = parsed.scheme == "http" and parsed.hostname in {
            "127.0.0.1",
            "localhost",
        }
        is_https = parsed.scheme == "https" and bool(parsed.hostname)
        if (
            not re.fullmatch(
                r"[A-Za-z0-9_-]+\.apps\.googleusercontent\.com", self.client_id
            )
            or not 1 <= len(self.client_secret) <= 256
            or not (is_https or is_loopback)
            or parsed.fragment
        ):
            raise ValueError("Configuration OAuth web Google invalide.")

    def as_desktop(self) -> DesktopClient:
        return DesktopClient(self.client_id, self.client_secret)


@dataclass(frozen=True)
class WebOAuthAuthorization:
    authorize_url: str
    state: str = field(repr=False)
    code_verifier: str = field(repr=False)
    redirect_uri: str
    scopes: tuple[str, ...]
    expires_at: int


class GmailWebOAuthService:
    """Service interface preparing web/mobile OAuth without breaking desktop flow."""

    def __init__(self, client: WebOAuthClient, *, ttl_seconds: int = 300) -> None:
        self.client = client
        self.ttl_seconds = ttl_seconds

    def start(
        self,
        *,
        scopes: tuple[str, ...] = (GMAIL_SCOPE,),
        login_hint: str | None = None,
    ) -> WebOAuthAuthorization:
        state = token_urlsafe(32)
        verifier = token_urlsafe(48)
        params = {
            "client_id": self.client.client_id,
            "redirect_uri": self.client.redirect_uri,
            "response_type": "code",
            "scope": " ".join(scopes),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "code_challenge": pkce_challenge(verifier),
            "code_challenge_method": "S256",
        }
        if login_hint:
            params["login_hint"] = login_hint
        return WebOAuthAuthorization(
            authorize_url=f"{AUTHORIZE_URL}?{urlencode(params)}",
            state=state,
            code_verifier=verifier,
            redirect_uri=self.client.redirect_uri,
            scopes=scopes,
            expires_at=int(time()) + self.ttl_seconds,
        )

    def complete(
        self,
        http: httpx.Client,
        *,
        callback_url: str,
        auth: WebOAuthAuthorization,
    ) -> OAuthTokens:
        if int(time()) > auth.expires_at:
            raise GmailAuthRequired("La session d’autorisation Google a expiré.")
        parsed = urlsplit(callback_url)
        expected_path = urlsplit(self.client.redirect_uri).path or "/oauth2callback"
        if parsed.path != expected_path:
            raise GmailAuthRequired("Chemin de retour OAuth invalide.")
        query = parse_qs(parsed.query, max_num_fields=20)
        states = query.get("state", [])
        if len(states) != 1 or not compare_digest(
            states[0].encode(), auth.state.encode()
        ):
            raise GmailAuthRequired("Paramètre state OAuth invalide.")
        if "error" in query:
            raise GmailAuthRequired("L’autorisation Google a été annulée ou refusée.")
        codes = query.get("code", [])
        if len(codes) != 1 or not 1 <= len(codes[0]) <= 4096:
            raise GmailAuthRequired("Code d’autorisation Google manquant.")
        return get_tokens(
            http,
            self.client.as_desktop(),
            code=codes[0],
            verifier=auth.code_verifier,
            redirect=self.client.redirect_uri,
            scopes=auth.scopes,
        )


def web_oauth_client_from_env() -> WebOAuthClient | None:
    """Build a WebOAuthClient from environment variables when hosted web OAuth is configured."""
    cid = os.getenv("SMARTNOTIFY_GMAIL_WEB_CLIENT_ID", "").strip()
    secret = os.getenv("SMARTNOTIFY_GMAIL_WEB_CLIENT_SECRET", "").strip()
    redirect = os.getenv("SMARTNOTIFY_GMAIL_WEB_REDIRECT_URI", "").strip()
    if not (cid and secret and redirect):
        return None
    return WebOAuthClient(client_id=cid, client_secret=secret, redirect_uri=redirect)


PREF_GMAIL_WEB_OAUTH = "gmail.web_oauth.pending"


def start_gmail_web_oauth(
    repo,
    client: WebOAuthClient,
    *,
    purpose: str = "read",
    login_hint: str | None = None,
) -> WebOAuthAuthorization:
    """Create and persist an owner-bound PKCE/state authorization challenge."""
    from sqlalchemy.dialects.sqlite import insert

    from app.models import Preference

    scopes = SEND_SCOPES if purpose == "send" else (GMAIL_SCOPE,)
    service = GmailWebOAuthService(client)
    auth = service.start(scopes=scopes, login_hint=login_hint)
    payload = {
        "state": auth.state,
        "code_verifier": auth.code_verifier,
        "redirect_uri": auth.redirect_uri,
        "scopes": list(auth.scopes),
        "purpose": purpose,
        "expires_at": auth.expires_at,
    }
    cipher = repo.db.encrypt(json.dumps(payload, ensure_ascii=True))
    with repo.db.sessions.begin() as session:
        stmt = insert(Preference).values(
            user_id=repo.user_id,
            key=PREF_GMAIL_WEB_OAUTH,
            value_ciphertext=cipher,
        )
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=[Preference.user_id, Preference.key],
                set_={"value_ciphertext": cipher},
            )
        )
        repo.audit(session, f"gmail.web_oauth_started_{purpose}")
    return auth


def complete_gmail_web_oauth(
    repo,
    client: WebOAuthClient,
    http: httpx.Client,
    *,
    callback_url: str,
    state: str,
) -> dict:
    """Verify owner-bound PKCE/state once (single-use), exchange tokens, and bind to GmailSyncState."""
    from dataclasses import replace as dc_replace

    from sqlalchemy import delete, select

    from app.gmail import API_URL
    from app.gmail_history import GmailAccount, connect_account
    from app.models import ConnectedSource, GmailSyncState, Preference

    with repo.db.sessions.begin() as session:
        row = session.scalar(
            select(Preference).where(
                Preference.user_id == repo.user_id,
                Preference.key == PREF_GMAIL_WEB_OAUTH,
            )
        )
        if row is None:
            raise GmailAuthRequired("Aucune autorisation OAuth Gmail en attente.")
        pending = json.loads(repo.db.decrypt(row.value_ciphertext))
        # Single-use state: delete immediately to prevent replay.
        session.execute(
            delete(Preference).where(
                Preference.user_id == repo.user_id,
                Preference.key == PREF_GMAIL_WEB_OAUTH,
            )
        )

    if not compare_digest(str(pending.get("state", "")).encode(), state.encode()):
        raise GmailAuthRequired("Paramètre state OAuth invalide.")

    auth = WebOAuthAuthorization(
        authorize_url="",
        state=pending["state"],
        code_verifier=pending["code_verifier"],
        redirect_uri=pending["redirect_uri"],
        scopes=tuple(pending["scopes"]),
        expires_at=int(pending["expires_at"]),
    )
    service = GmailWebOAuthService(client)
    tokens = service.complete(http, callback_url=callback_url, auth=auth)
    purpose = pending.get("purpose", "read")

    if purpose == "send":
        try:
            resp = http.get(
                "https://openidconnect.googleapis.com/v1/userinfo",
                headers={"Authorization": f"Bearer {tokens.access_token}"},
                follow_redirects=False,
            )
            resp.raise_for_status()
            identity = resp.json()
        except (httpx.HTTPError, ValueError):
            raise GmailError("Impossible de confirmer l’identité du compte Gmail.") from None
        email = str(identity.get("email", "")).strip().casefold()
        if not identity.get("email_verified") or not email:
            raise GmailAuthRequired("Compte Gmail non vérifié pour l’envoi.")
        with repo.db.sessions.begin() as session:
            ref = sha256(email.encode()).hexdigest()
            src = session.scalar(
                select(ConnectedSource).where(
                    ConnectedSource.user_id == repo.user_id,
                    ConnectedSource.kind == "gmail",
                    ConnectedSource.account_ref == ref,
                    ConnectedSource.enabled.is_(True),
                )
            )
            if src is None:
                raise GmailAuthRequired("Connecte d’abord ce compte Gmail en lecture seule.")
            sync_row = session.scalar(
                select(GmailSyncState).where(
                    GmailSyncState.user_id == repo.user_id,
                    GmailSyncState.source_id == src.id,
                )
            )
            if sync_row is None or sync_row.oauth_ciphertext is None:
                raise GmailAuthRequired("Connexion Gmail lecture seule introuvable.")
            base_acc = GmailAccount.unseal(repo.db, sync_row.oauth_ciphertext)
            sync_row.send_oauth_ciphertext = dc_replace(
                base_acc, config=client.as_desktop(), tokens=tokens
            ).seal(repo.db)
            repo.audit(session, "gmail.web_oauth_send_connected", src.id)
        return {"connected": True, "purpose": "send", "email": email, "source_id": src.id}

    # Read-only connection: fetch Gmail profile email and store in GmailStore.
    try:
        prof = http.get(
            f"{API_URL}/profile",
            headers={"Authorization": f"Bearer {tokens.access_token}"},
            follow_redirects=False,
        )
        prof.raise_for_status()
        email = str(prof.json().get("emailAddress", "")).strip().casefold()
    except (httpx.HTTPError, ValueError):
        raise GmailError("Impossible de lire le profil Gmail.") from None
    if not email or "@" not in email:
        raise GmailAuthRequired("Adresse Gmail introuvable dans le profil Google.")
    account = GmailAccount(email=email, config=client.as_desktop(), tokens=tokens)
    source_id = connect_account(repo.db, repo.user_id, account)
    with repo.db.sessions.begin() as session:
        repo.audit(session, "gmail.web_oauth_read_connected", source_id)
    return {"connected": True, "purpose": "read", "email": email, "source_id": source_id}


def pkce_challenge(verifier: str) -> str:
    return (
        base64.urlsafe_b64encode(sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )


def parse_callback(target: str, *, expected_state: str) -> str | None:
    url = urlsplit(target)
    if url.path != "/oauth2callback":
        return None
    try:
        query = parse_qs(url.query, max_num_fields=20)
    except ValueError:
        return None
    states = query.get("state", [])
    if len(states) != 1 or not compare_digest(
        states[0].encode(), expected_state.encode()
    ):
        return None
    if "error" in query:
        raise GmailAuthRequired("L’autorisation Google a été annulée ou refusée.")
    codes = query.get("code", [])
    return codes[0] if len(codes) == 1 and 1 <= len(codes[0]) <= 4096 else None


def await_google_consent(
    config: DesktopClient, email: str, *, scopes: tuple[str, ...] = (GMAIL_SCOPE,)
) -> tuple[str, str, str]:
    state, verifier = token_urlsafe(32), token_urlsafe(48)
    results: list[str | GmailAuthRequired] = []

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *_args) -> None:
            pass

        def setup(self) -> None:
            self.request.settimeout(3)
            super().setup()

        def do_GET(self) -> None:
            match = None
            if self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}":
                try:
                    match = parse_callback(self.path, expected_state=state)
                except GmailAuthRequired as error:
                    match = error
            if match is not None:
                results.append(match)
            body = (
                b"Tu peux fermer cet onglet et revenir dans SmartNotify AI."
                if match is not None
                else b"Retour OAuth invalide."
            )
            self.send_response(200 if match is not None else 400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        redirect = f"http://127.0.0.1:{server.server_port}/oauth2callback"
        query = urlencode(
            {
                "client_id": config.client_id,
                "redirect_uri": redirect,
                "response_type": "code",
                "scope": " ".join(scopes),
                "access_type": "offline",
                "prompt": "consent",
                "login_hint": email,
                "state": state,
                "code_challenge": pkce_challenge(verifier),
                "code_challenge_method": "S256",
            }
        )
        if not webbrowser.open(f"{AUTHORIZE_URL}?{query}"):
            raise GmailError(
                "Le navigateur système n’a pas pu ouvrir le consentement Google."
            )
        server.timeout = 1
        deadline = monotonic() + 240
        while not results and monotonic() < deadline:
            server.handle_request()
    if not results:
        raise GmailAuthRequired("Le délai d’autorisation Google est dépassé.")
    if isinstance(results[0], GmailAuthRequired):
        raise results[0]
    return results[0], verifier, redirect


def get_tokens(
    client: httpx.Client,
    config: DesktopClient,
    *,
    code: str = "",
    verifier: str = "",
    redirect: str = "",
    refresh_token: str = "",
    scopes: tuple[str, ...] = (GMAIL_SCOPE,),
) -> OAuthTokens:
    grant = (
        {"grant_type": "refresh_token", "refresh_token": refresh_token}
        if refresh_token
        else {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": redirect,
        }
    )
    try:
        response = client.post(
            TOKEN_URL,
            data={
                **grant,
                "client_id": config.client_id,
                "client_secret": config.client_secret,
            },
            follow_redirects=False,
        )
        payload = response.json()
    except (httpx.TransportError, ValueError):
        raise GmailError("Le service d’autorisation Google est indisponible.") from None
    if not isinstance(payload, dict):
        raise GmailError("Réponse d’autorisation Google inattendue.")
    if response.status_code in {400, 401, 403}:
        raise GmailAuthRequired(
            "Google demande une nouvelle autorisation Gmail.",
            status=response.status_code,
        )
    if not response.is_success:
        raise GmailError(
            "Le service d’autorisation Google est indisponible.",
            status=response.status_code,
        )
    fallback = " ".join(scopes) if refresh_token or scopes == (GMAIL_SCOPE,) else ""
    scope = payload.get("scope", fallback)
    reported = (
        {EMAIL_SCOPE if name == "email" else name for name in scope.split()}
        if isinstance(scope, str)
        else set()
    )
    if reported != set(scopes):
        raise GmailAuthRequired(
            "L’autorisation Google ne couvre pas exactement les accès demandés."
        )
    access = payload.get("access_token")
    renewal = payload.get("refresh_token", refresh_token)
    expires = payload.get("expires_in")
    if (
        not isinstance(access, str)
        or not access
        or not isinstance(renewal, str)
        or not renewal
        or type(expires) is not int
        or expires <= 0
    ):
        raise GmailAuthRequired("Google n’a pas fourni de session Gmail renouvelable.")
    return OAuthTokens(access, renewal, int(time()) + expires)


def revoke_google(client: httpx.Client, refresh_token: str) -> None:
    try:
        response = client.post(
            REVOKE_URL, data={"token": refresh_token}, follow_redirects=False
        )
    except httpx.TransportError:
        raise GmailError("Révocation Google impossible pour le moment.") from None
    if not response.is_success:
        if response.status_code == 400:
            try:
                if response.json().get("error") == "invalid_token":
                    return
            except (AttributeError, ValueError):
                pass
        raise GmailError(
            "Google n’a pas confirmé la révocation.", status=response.status_code
        )
