import json
from base64 import urlsafe_b64decode
from datetime import UTC, datetime, timedelta
from email import policy
from email.parser import BytesParser
from time import time

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db import HistoryDatabase, upgrade_database
from app.gmail_delivery import GmailDelivery
from app.gmail_drafts import JOB, generate_draft, process_draft, queue_drafts
from app.gmail_history import GmailAccount, connect_account
from app.gmail_oauth import SEND_SCOPES, DesktopClient, OAuthTokens
from app.history import HistoryRepository
from app.history_api import Repository, gmail_delivery
from app.history_auth import create_user
from app.history_schemas import MessageCreate
from app.main import create_app
from app.models import (
    Classification,
    ConnectedSource,
    DraftResponse,
    GmailSyncState,
    ImportedMessageInfo,
    ProcessingJob,
    SendRequest,
)


@pytest.fixture
def history_account(tmp_path):
    db = HistoryDatabase(tmp_path / "drafts.sqlite3", Fernet.generate_key().decode())
    try:
        upgrade_database(db)
        password = "local-draft-test-password"
        owner = create_user(db, "draft-owner", password)
        create_user(db, "other-owner", password)
        yield db, owner, "draft-owner", password, "other-owner"
    finally:
        db.engine.dispose()


def add_mail(db, owner, source_id, remote_id, sender, *, automated=False):
    repo = HistoryRepository(db, owner)
    mail, _ = repo.add_message(
        MessageCreate(
            source_id=source_id,
            remote_id=remote_id,
            conversation_ref="synthetic-thread",
            subject="Demande de précisions",
            content="Bonjour, peux-tu répondre à cette question ?\n> Ancienne réponse privée",
        )
    )
    with db.sessions.begin() as session:
        session.add_all(
            [
                Classification(
                    user_id=owner,
                    message_id=mail.id,
                    model="fixture",
                    priority="P2",
                    confidence=0.8,
                    action_type="reply",
                ),
                ImportedMessageInfo(
                    user_id=owner,
                    message_id=mail.id,
                    details_ciphertext=db.encrypt(
                        json.dumps({"sender": sender, "automated": automated})
                    ),
                ),
            ]
        )
    return mail


def test_automatic_gmail_draft_can_be_edited_and_approved_by_owner(history_account):
    db, owner, account, password, other_account = history_account
    with db.sessions.begin() as session:
        source = ConnectedSource(
            user_id=owner,
            label_ciphertext=db.encrypt("Gmail"),
            kind="gmail",
            account_ref="fixture-gmail",
        )
        session.add(source)
    mail = add_mail(db, owner, source.id, "direct", "Camille <camille@example.com>")
    add_mail(
        db, owner, source.id, "newsletter", "newsletter@example.com", automated=True
    )
    add_mail(db, owner, source.id, "robot", "no-reply@example.com")
    requests = []

    def model(request):
        payload = json.loads(request.content)
        requests.append(payload)
        assert request.url.host == "127.0.0.1"
        assert "tools" not in payload and payload["keep_alive"] == 0
        assert "Ancienne réponse" not in payload["messages"][1]["content"]
        assert "camille@example" not in payload["messages"][1]["content"]
        return httpx.Response(
            200,
            json={
                "done": True,
                "message": {
                    "content": json.dumps(
                        {"body": "Bonjour, peux-tu préciser ta question ?"}
                    )
                },
            },
        )

    with httpx.Client(transport=httpx.MockTransport(model)) as llm:
        since = datetime.now(UTC) - timedelta(hours=1)
        queue_drafts(db, owner, since)
        results = [process_draft(db, owner, llm) for _ in range(3)]
        assert sorted(results) == ["generated", "skipped", "skipped"]
        queue_drafts(db, owner, since)
        assert process_draft(db, owner, llm) == "idle"
    assert len(requests) == 1

    with TestClient(create_app(history_database=db)) as client:

        def login(username):
            response = client.post(
                "/api/v1/auth/login", json={"username": username, "password": password}
            )
            assert response.status_code == 200
            return {"Authorization": f"Bearer {response.json()['access_token']}"}

        assert client.get("/brouillons").status_code == 200
        assert client.get("/api/v1/drafts").status_code == 401
        headers = login(account)
        other = login(other_account)
        assert client.get("/api/v1/drafts", headers=other).json()["total"] == 0
        listing = client.get("/api/v1/drafts", headers=headers).json()
        assert listing["total"] == 1
        link = f"/api/v1/drafts/{listing['items'][0]['id']}"
        draft = client.get(link, headers=headers).json()
        assert draft["message_id"] == mail.id and draft["state"] == "generated"
        assert (
            client.post(
                f"{link}/approve", headers=other, json={"version": 1}
            ).status_code
            == 404
        )
        body = "Bonjour, merci de préciser votre demande."
        saved = client.patch(
            link, headers=headers, json={"body": body, "version": 1}
        ).json()
        assert saved["version"] == 2
        assert (
            client.post(
                f"{link}/approve", headers=headers, json={"version": 1}
            ).status_code
            == 409
        )
        approval = client.post(f"{link}/approve", headers=headers, json={"version": 2})
        assert approval.status_code == 200
        assert (
            approval.json()["state"] == "approved" and approval.json()["body"] == body
        )
        assert (
            client.patch(
                link, headers=headers, json={"body": "Autre texte", "version": 3}
            ).status_code
            == 409
        )
        assert (
            client.post(
                f"{link}/reopen", headers=other, json={"version": 3}
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"{link}/reopen", headers=headers, json={"version": 2}
            ).status_code
            == 409
        )
        reopened = client.post(f"{link}/reopen", headers=headers, json={"version": 3})
        assert reopened.status_code == 200
        assert reopened.json()["state"] == "saved" and reopened.json()["version"] == 4
        assert reopened.json()["body"] == body
        assert client.get(f"{link}/send", headers=headers).status_code == 409
        body = "Bonjour, voici ma réponse modifiée."
        edited = client.patch(link, headers=headers, json={"body": body, "version": 4})
        assert edited.status_code == 200 and edited.json()["body"] == body
        approved = client.post(f"{link}/approve", headers=headers, json={"version": 5})
        assert approved.status_code == 200 and approved.json()["state"] == "approved"

    with db.sessions() as session:
        assert session.scalar(select(func.count()).select_from(SendRequest)) == 0
        assert session.scalar(select(DraftResponse)).body_ciphertext != body.encode()
        assert (
            session.scalars(
                select(ProcessingJob.state).where(ProcessingJob.kind == JOB)
            ).all()
            == ["done"] * 3
        )


def test_draft_generator_suppresses_links_and_email_addresses():
    response = {
        "done": True,
        "message": {"content": '{"body":"Ouvrez https://example.com."}'},
    }
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json=response)
        )
    ) as client:
        assert (
            generate_draft(client, {"subject": "Test", "body": "Réponse demandée."})
            is None
        )


@pytest.mark.parametrize("outcome", ["sent", "unknown"])
def test_gmail_delivery_requires_explicit_confirmation(
    history_account, monkeypatch, outcome
):
    db, owner, account, password, other_account = history_account
    config = DesktopClient("test.apps.googleusercontent.com", "test-only")
    source = connect_account(
        db,
        owner,
        GmailAccount(
            "owner@example.com",
            config,
            OAuthTokens("read-token", "read-refresh", int(time()) + 3600),
        ),
    )
    mail = add_mail(db, owner, source, "inbound-id", "From <from@example.com>")
    body = "Bonjour, merci pour votre message."
    with db.sessions.begin() as session:
        draft = DraftResponse(
            user_id=owner, message_id=mail.id, body_ciphertext=db.encrypt(body)
        )
        session.add(draft)
        state = session.scalar(
            select(GmailSyncState).where(GmailSyncState.source_id == source)
        )
        read_ciphertext = state.oauth_ciphertext
    approved = HistoryRepository(db, owner).approve_draft(draft.id, 1)
    sends = []

    def consent(oauth_client, email, *, scopes):
        assert (
            oauth_client == config
            and email == "owner@example.com"
            and scopes == SEND_SCOPES
        )
        return "test-code", "test-verifier", "http://127.0.0.1:4567/oauth2callback"

    def dispatch(request):
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(
                200,
                json={
                    "access_token": "send-token",
                    "refresh_token": "send-refresh",
                    "expires_in": 3600,
                    "scope": " ".join(SEND_SCOPES),
                },
            )
        if request.url.host == "openidconnect.googleapis.com":
            assert request.headers["Authorization"] == "Bearer send-token"
            return httpx.Response(
                200, json={"email": "owner@example.com", "email_verified": True}
            )
        if request.method == "GET":
            assert request.url.path.endswith("/messages/inbound-id")
            assert request.headers["Authorization"] == "Bearer read-token"
            metadata = {
                "threadId": "synthetic-thread",
                "payload": {
                    "headers": [
                        {"name": "From", "value": "From <from@example.com>"},
                        {
                            "name": "Reply-To",
                            "value": "Replies <reply@example.com>",
                        },
                        {"name": "Subject", "value": "Demande de précisions"},
                        {"name": "Message-ID", "value": "<origin@example.com>"},
                        {"name": "References", "value": "<earlier@example.com>"},
                    ]
                },
            }
            return httpx.Response(
                200, stream=httpx.ByteStream(json.dumps(metadata).encode())
            )
        sends.append(request)
        assert request.url.path.endswith("/messages/send")
        assert request.headers["Authorization"] == "Bearer send-token"
        payload = json.loads(request.content)
        assert payload["threadId"] == "synthetic-thread"
        mime = BytesParser(policy=policy.default).parsebytes(
            urlsafe_b64decode(payload["raw"])
        )
        assert mime["To"] == "reply@example.com" and mime["From"] == "owner@example.com"
        assert mime["In-Reply-To"] == "<origin@example.com>"
        assert mime["References"] == "<earlier@example.com> <origin@example.com>"
        assert (
            mime["Subject"] == "Demande de précisions"
            and mime.get_content().strip() == body
        )
        assert not mime["Cc"] and not mime["Bcc"]
        if outcome == "unknown":
            raise httpx.ReadTimeout("simulated response loss", request=request)
        return httpx.Response(
            200, json={"id": "sent-message-id", "threadId": "synthetic-thread"}
        )

    monkeypatch.setattr("app.gmail_delivery.await_google_consent", consent)
    app = create_app(history_database=db)
    with (
        httpx.Client(transport=httpx.MockTransport(dispatch)) as remote,
        TestClient(app) as client,
    ):

        def delivery(repository: Repository):
            return GmailDelivery(repository, remote)

        app.dependency_overrides[gmail_delivery] = delivery

        def headers(name):
            result = client.post(
                "/api/v1/auth/login", json={"username": name, "password": password}
            )
            return {"Authorization": f"Bearer {result.json()['access_token']}"}

        owner_headers, other_headers = headers(account), headers(other_account)
        endpoint = f"/api/v1/drafts/{draft.id}"
        assert (
            client.get(f"{endpoint}/send", headers=owner_headers).json()["state"]
            == "authorization_required"
        )
        assert (
            client.post(f"{endpoint}/authorize-send", headers=owner_headers).status_code
            == 204
        )
        assert (
            client.get(f"{endpoint}/send", headers=owner_headers).json()["recipient"]
            == "reply@example.com"
        )
        assert not sends
        command = {"version": approved.version, "recipient": "reply@example.com"}
        assert (
            client.post(
                f"{endpoint}/send", headers=other_headers, json=command
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"{endpoint}/send",
                headers=owner_headers,
                json={**command, "version": 1},
            ).status_code
            == 409
        )
        assert (
            client.post(
                f"{endpoint}/send",
                headers=owner_headers,
                json={**command, "recipient": "tampered@example.com"},
            ).status_code
            == 409
        )
        for _ in range(2):
            result = client.post(
                f"{endpoint}/send", headers=owner_headers, json=command
            )
            assert result.status_code == 200 and result.json()["state"] == outcome
        assert (
            client.post(
                f"{endpoint}/reopen",
                headers=owner_headers,
                json={"version": approved.version},
            ).status_code
            == 409
        )
    assert len(sends) == 1
    with db.sessions() as session:
        state = session.scalar(
            select(GmailSyncState).where(GmailSyncState.source_id == source)
        )
        assert state.oauth_ciphertext == read_ciphertext
        receipt = session.scalar(select(SendRequest))
        assert receipt.state == outcome
        assert receipt.remote_message_id == (
            "sent-message-id" if outcome == "sent" else None
        )
