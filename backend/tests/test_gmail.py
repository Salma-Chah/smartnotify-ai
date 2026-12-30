import base64
import json
from dataclasses import replace
from datetime import UTC, datetime
from urllib.parse import parse_qs

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import HistoryDatabase, upgrade_database
from app.gmail import GmailClient, normalize_message
from app.gmail_history import GmailAccount, GmailStore, connect_account, gmail_sources
from app.gmail_oauth import (
    DesktopClient,
    GmailAuthRequired,
    GmailError,
    OAuthTokens,
    get_tokens,
    parse_callback,
    pkce_challenge,
)
from app.gmail_sync import sync_once
from app.history_auth import create_user
from app.linkedin import read_notice
from app.main import create_app
from app.models import GmailSyncState, Message, ProcessingJob, VipContact

EMAIL = "test@example.com"
PASSWORD = "only-for-local-test"
CONFIG = DesktopClient("mock.apps.googleusercontent.com", "example-secret")
TOKEN = OAuthTokens("local-access", "local-refresh", 4_000_000_000)


def encoded(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def response(payload, status=200, headers=None):
    return httpx.Response(
        status, stream=httpx.ByteStream(json.dumps(payload).encode()), headers=headers
    )


def mail(message_id, *, inbox=True, body="Courriel fictif", parts=()):
    return {
        "id": message_id,
        "threadId": "thread01",
        "internalDate": "1760000000000",
        "labelIds": ["INBOX"] if inbox else ["TRASH"],
        "snippet": "Résumé",
        "payload": {
            "mimeType": "multipart/mixed",
            "headers": [
                {"name": "From", "value": "Émetteur <personne@example.com>"},
                {"name": "Subject", "value": "Objet"},
            ],
            "parts": (
                [{"mimeType": "text/plain", "body": {"data": encoded(body.encode())}}]
                if body
                else []
            )
            + list(parts),
        },
    }


@pytest.fixture
def history(tmp_path):
    key = Fernet.generate_key().decode()
    db = HistoryDatabase(tmp_path / "gmail.sqlite3", key)
    upgrade_database(db)
    owner = create_user(db, "demo-gmail", PASSWORD)
    source = connect_account(db, owner, GmailAccount(EMAIL, CONFIG, TOKEN))
    yield db, owner, source, key
    db.engine.dispose()


def mocked(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_oauth_state_pkce_and_scope_are_enforced():
    assert (
        parse_callback("/oauth2callback?state=some&code=abc", expected_state="other")
        is None
    )
    assert parse_callback("/other?state=some&code=abc", expected_state="some") is None
    assert (
        parse_callback(
            "/oauth2callback?state=some&state=some&code=abc", expected_state="some"
        )
        is None
    )
    assert (
        parse_callback("/oauth2callback?state=some&code=abc", expected_state="some")
        == "abc"
    )
    assert (
        pkce_challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk")
        == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    )

    def wrong_scope(request):
        assert str(request.url) == "https://oauth2.googleapis.com/token"
        fields = parse_qs(request.content.decode())
        assert fields["code_verifier"] == ["verifier"]
        assert fields["redirect_uri"] == ["http://127.0.0.1:44000/oauth2callback"]
        return response(
            {
                "access_token": "value",
                "refresh_token": "renew",
                "expires_in": 3600,
                "scope": "https://mail.google.com/",
            }
        )

    with mocked(wrong_scope) as client, pytest.raises(GmailAuthRequired):
        get_tokens(
            client,
            CONFIG,
            code="abc",
            verifier="verifier",
            redirect="http://127.0.0.1:44000/oauth2callback",
        )


def test_mime_plain_html_and_partial_are_distinguished():
    html = "<p>Texte</p><script>alert(1)</script><style>secret</style><p>Fin</p>"
    data = mail(
        "one",
        body="",
        parts=[{"mimeType": "text/html", "body": {"data": encoded(html.encode())}}],
    )
    readable = normalize_message(data, EMAIL)
    assert readable.content_state == "content_available"
    assert "Texte" in readable.text and "Fin" in readable.text
    assert "alert" not in readable.text and "secret" not in readable.text
    assert normalize_message(mail("one", body=""), EMAIL).content_state == "partial"
    assert (
        normalize_message({**mail("one", body=""), "snippet": ""}, EMAIL).content_state
        == "missing"
    )
    assert normalize_message(mail("one", inbox=False), EMAIL) is None


def test_full_page_then_restart_incremental_and_deduplicate(history):
    db, owner, source, key = history
    checkpoint = []

    def handler(request):
        assert request.url.host == "gmail.googleapis.com" and request.method == "GET"
        endpoint = request.url.path.split("/")[-1]
        if endpoint == "profile":
            return response({"emailAddress": EMAIL, "historyId": "105"})
        if endpoint == "messages":
            assert request.url.params["labelIds"] == "INBOX"
            assert request.url.params["q"].startswith("after:")
            checkpoint.append(request.url.params.get("pageToken"))
            if checkpoint[-1] is None:
                return response(
                    {"messages": [{"id": "one"}], "nextPageToken": "second"}
                )
            assert checkpoint[-1] == "second"
            return response({"messages": [{"id": "one"}, {"id": "two"}]})
        if endpoint == "history":
            assert request.url.params["startHistoryId"] == "105"
            return response(
                {
                    "historyId": "111",
                    "history": [
                        {
                            "messagesAdded": [
                                {"message": {"id": "two"}},
                                {"message": {"id": "three"}},
                                {"message": {"id": "trash"}},
                            ]
                        }
                    ],
                }
            )
        return response(mail(endpoint, inbox=endpoint != "trash"))

    with mocked(handler) as client:
        assert sync_once(
            GmailStore(db, owner, source), client, max_pages=1
        ).more_pending
    reopened = HistoryDatabase(db.path, key)
    try:
        with mocked(handler) as client:
            assert sync_once(GmailStore(reopened, owner, source), client).imported == 1
            assert sync_once(GmailStore(reopened, owner, source), client).imported == 1
        with reopened.sessions() as session:
            assert {item.remote_id for item in session.scalars(select(Message))} == {
                "one",
                "two",
                "three",
            }
            state = session.scalar(select(GmailSyncState))
            assert state.cursor == "111" and state.page_token is None
            assert b"local-refresh" not in state.oauth_ciphertext
    finally:
        reopened.engine.dispose()


def test_stale_cursor_rebuild_quota_and_expired_token(history):
    db, owner, source, _ = history
    last_sync = datetime(2025, 1, 1, tzinfo=UTC)
    with db.sessions.begin() as session:
        state = session.scalar(select(GmailSyncState))
        state.cursor = "99"
        state.last_synced_at = last_sync
    store = GmailStore(db, owner, source)
    seen = []

    def handler(request):
        endpoint = request.url.path.split("/")[-1]
        seen.append(endpoint)
        if endpoint == "history":
            if seen.count("history") == 1:
                return response({}, 401)
            return response({}, 404)
        if endpoint == "token":
            assert request.url.host == "oauth2.googleapis.com"
            assert parse_qs(request.content.decode())["refresh_token"] == [
                "local-refresh"
            ]
            return response(
                {
                    "access_token": "renewed",
                    "refresh_token": "new-renewal",
                    "expires_in": 3600,
                }
            )
        if endpoint == "profile":
            return response({"emailAddress": EMAIL, "historyId": "105"})
        if endpoint == "messages":
            assert request.url.params["q"] == "after:1735603200"
            return response(
                {"error": {"errors": [{"reason": "userRateLimitExceeded"}]}},
                403,
                {"Retry-After": "17"},
            )
        raise AssertionError(endpoint)

    with mocked(handler) as client, pytest.raises(GmailError) as denied:
        sync_once(store, client)
    assert denied.value.status == 429 and denied.value.retry_after == 17
    assert seen == ["history", "token", "history", "profile", "messages"]
    with db.sessions() as session:
        state = session.scalar(select(GmailSyncState))
        assert (
            state.cursor is None
            and state.full_cursor == "105"
            and state.lease_token is None
        )
        assert (
            GmailAccount.unseal(db, state.oauth_ciphertext).tokens.refresh_token
            == "new-renewal"
        )


def test_owner_download_and_revoke(history, monkeypatch):
    db, owner, source, _ = history
    store = GmailStore(db, owner, source)
    lease, _ = store.claim()
    assert store.claim() is None
    part = {
        "mimeType": "text/plain",
        "filename": "note.txt",
        "body": {"attachmentId": "part1", "size": 3},
    }
    assert store.save_mail(lease, normalize_message(mail("one", parts=[part]), EMAIL))
    store.release(lease)
    create_user(db, "other", PASSWORD)

    def remote(request):
        assert request.method == "GET" and request.url.path.endswith(
            "/messages/one/attachments/part1"
        )
        return response({"data": encoded(b"abc"), "size": 3})

    with TestClient(create_app(history_database=db)) as client:
        real_client = httpx.Client
        monkeypatch.setattr(
            "app.history_api.httpx.Client",
            lambda **options: real_client(
                **options, transport=httpx.MockTransport(remote)
            ),
        )

        def login(username):
            credentials = client.post(
                "/api/v1/auth/login", json={"username": username, "password": PASSWORD}
            ).json()
            return {"Authorization": "Bearer " + credentials["access_token"]}

        auth = login("demo-gmail")
        message_id = client.get("/api/v1/messages", headers=auth).json()["items"][0][
            "id"
        ]
        detail = client.get(f"/api/v1/messages/{message_id}", headers=auth).json()
        assert (
            "personne@example.com" in detail["sender"]
            and "mail.google.com" in detail["origin_url"]
        )
        attachment = detail["attachments"][0]
        assert "part1" not in str(attachment)
        route = attachment["download_url"]
        assert client.get(route, headers=login("other")).status_code == 404
        download = client.get(route, headers=auth)
        assert (
            download.content == b"abc"
            and download.headers["X-Content-Type-Options"] == "nosniff"
        )
        assert store.pause().email == EMAIL
        assert client.get(route, headers=auth).status_code == 404
        store.clear_credentials()
        assert gmail_sources(db, owner)[0][1].oauth_ciphertext is None


def test_retry_missing_attachment_and_metadata_fallback():
    def handler(request):
        if request.url.path.endswith("/attachments/ref"):
            return response({}, 404)
        raise AssertionError(request.url.path)

    with mocked(handler) as client, pytest.raises(GmailError) as error:
        GmailClient(client, CONFIG, TOKEN).attachment("message", "ref", 3)
    assert error.value.status == 404


def test_linkedin_requires_gmail_authentication_and_preserves_missing_dm(history):
    db, owner, source, _ = history
    original = normalize_message(
        mail("notice", body="Ouvrir LinkedIn pour lire le message."), EMAIL
    )
    notification = replace(
        original,
        sender="LinkedIn <messages@linkedin.com>",
        subject="Camille vous a envoyé un message",
        authentication="mx.google.com; dkim=pass header.i=@linkedin.com; dmarc=pass header.from=linkedin.com",
        links=(
            "https://linkedin.com.example.com/faux",
            "https://www.linkedin.com/messaging/",
        ),
    )
    assert (
        read_notice(
            replace(
                notification,
                authentication="mx.google.com; dmarc=fail header.from=linkedin.com",
            )
        )
        is None
    )
    assert (
        read_notice(replace(notification, sender="LinkedIn <messages@faux.example>"))
        is None
    )
    assert (
        read_notice(
            replace(
                notification,
                authentication="domain.example; dkim=pass header.i=@linkedin.com; dmarc=pass header.from=linkedin.com",
            )
        )
        is None
    )
    with db.sessions.begin() as session:
        session.add(VipContact(user_id=owner, name_ciphertext=db.encrypt("Camille")))
    store = GmailStore(db, owner, source)
    lease, _ = store.claim()
    assert store.save_mail(lease, notification)
    assert not store.save_mail(lease, notification)
    assert not store.save_mail(lease, original)
    store.release(lease)
    with TestClient(create_app(history_database=db)) as client:
        login = client.post(
            "/api/v1/auth/login", json={"username": "demo-gmail", "password": PASSWORD}
        ).json()
        auth = {"Authorization": "Bearer " + login["access_token"]}
        item = client.get("/api/v1/messages", headers=auth).json()["items"][0]
        assert item["kind"] == "notification" and item["content_state"] == "missing"
        assert item["content"] is None and item["priority"] == "P1"
        detail = client.get(f"/api/v1/messages/{item['id']}", headers=auth).json()
        assert detail["notification"] == {
            "event": "private_message",
            "actor": "Camille",
            "company": None,
            "url": "https://www.linkedin.com/messaging/",
        }
    with db.sessions() as session:
        assert session.scalar(select(ProcessingJob)) is None


def test_linkedin_job_alert_can_have_a_dynamic_subject(history):
    db, owner, source, _ = history
    job_alert = replace(
        normalize_message(mail("jobs"), EMAIL),
        sender="LinkedIn <jobalerts-noreply@linkedin.com>",
        subject="Développeur Python · Casablanca",
        authentication="mx.google.com; dkim=pass header.i=@linkedin.com; dmarc=pass header.from=linkedin.com",
        links=(
            "https://www.linkedin.com/feed/",
            "https://www.linkedin.com/jobs/view/123/",
        ),
    )
    assert read_notice(replace(job_alert, authentication=None)) is None
    store = GmailStore(db, owner, source)
    lease, _ = store.claim()
    assert store.save_mail(lease, job_alert)
    assert not store.save_mail(lease, job_alert)
    store.release(lease)

    with db.sessions() as session:
        saved = session.scalar(select(Message))
    detail = store.repo.message(saved.id)
    assert detail.notification.model_dump() == {
        "event": "job_alert",
        "actor": None,
        "company": None,
        "url": "https://www.linkedin.com/jobs/view/123/",
    }


@pytest.mark.parametrize(
    ("sender", "template", "subject", "event"),
    [
        (
            "messaging-digest-noreply",
            "email_member_message_v2",
            "Camille vient de vous envoyer un message",
            "private_message",
        ),
        (
            "invitations",
            "email_m2m_invite_single_01",
            "Camille Martin",
            "connection_request",
        ),
        (
            "invitations",
            "email_accept_invite_single_01",
            "Votre réseau",
            "connection_accepted",
        ),
    ],
)
def test_authentic_linkedin_email_templates(sender, template, subject, event):
    raw = mail(
        "linkedin-template", body="Ouvrez LinkedIn pour afficher la notification."
    )
    raw["payload"]["headers"] = [
        {"name": name, "value": value}
        for name, value in (
            ("From", f"LinkedIn <{sender}@linkedin.com>"),
            ("Subject", subject),
            ("X-LinkedIn-Template", template),
            (
                "Authentication-Results",
                "mx.google.com; dkim=pass header.i=@linkedin.com; dmarc=pass header.from=linkedin.com",
            ),
        )
    ]
    normalized = normalize_message(raw, EMAIL)
    notice = read_notice(normalized)
    assert notice.event == event and notice.preview is None
    assert read_notice(replace(normalized, authentication=None)) is None
    if event.startswith("connection_"):
        assert (
            read_notice(replace(normalized, sender="LinkedIn <other@linkedin.com>"))
            is None
        )
