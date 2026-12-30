import base64
import json
from hashlib import sha256
from hmac import new as hmac_new

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db import HistoryDatabase, upgrade_database
from app.history_auth import create_user
from app.main import create_app
from app.models import Message, ProcessingJob
from app.whatsapp import WhatsAppError, WhatsAppSettings, fetch_business_media
from app.whatsapp_api import create_webhook_app

WEBHOOK = "/api/v1/webhooks/whatsapp"
PASSWORD = "only-for-local-test"
CONFIG = WhatsAppSettings(
    "wa-owner",
    "1234",
    "5678",
    "fixture-app-secret-only",
    "fixture-verify-token-only",
    "v27.0",
    "fictional-test-token",
)
MEDIA_URL = "https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=7890"


@pytest.fixture
def history(tmp_path):
    db = HistoryDatabase(tmp_path / "wa.sqlite3", Fernet.generate_key().decode())
    upgrade_database(db)
    create_user(db, CONFIG.owner, PASSWORD)
    create_user(db, "other-owner", PASSWORD)
    yield db
    db.engine.dispose()


def event(*messages, business=CONFIG.business_id, phone=CONFIG.phone_id):
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": business,
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {"phone_number_id": phone},
                            "messages": list(messages),
                            "statuses": [{"id": "wamid.ignored", "status": "read"}],
                        },
                    }
                ],
            }
        ],
    }


def incoming(kind, content):
    return {
        "id": f"wamid.{kind}001",
        "from": "15550001234",
        "timestamp": "1760000000",
        "type": kind,
        kind: content,
    }


def post(client, payload, *, secret=CONFIG.app_secret):
    raw = json.dumps(payload).encode()
    digest = hmac_new(secret.encode(), raw, sha256).hexdigest()
    return client.post(
        WEBHOOK, content=raw, headers={"X-Hub-Signature-256": f"sha256={digest}"}
    )


def login(client, owner):
    result = client.post(
        "/api/v1/auth/login", json={"username": owner, "password": PASSWORD}
    )
    return {"Authorization": "Bearer " + result.json()["access_token"]}


def streamed(data, status=200, headers=None):
    return httpx.Response(status, stream=httpx.ByteStream(data), headers=headers)


def test_webhook_verification_filtering_and_replay(history):
    params = {
        "hub.mode": "subscribe",
        "hub.verify_token": CONFIG.verify_token,
        "hub.challenge": "20455",
    }
    with TestClient(create_webhook_app(history, CONFIG)) as client:
        assert all(
            client.get(path).status_code == 404
            for path in ("/api/v1/messages", "/docs", "/openapi.json")
        )
        assert client.post("/api/v1/auth/login", json={}).status_code == 404
        assert client.post("/api/v1/transcriptions").status_code == 404
        verified = client.get(WEBHOOK, params=params)
        assert (verified.status_code, verified.text) == (200, "20455")
        assert (
            client.get(
                WEBHOOK, params=params | {"hub.verify_token": "wrong"}
            ).status_code
            == 403
        )
        message = incoming("text", {"body": "Message de vérification fictif"})
        del message["from"]
        message["from_user_id"] = "US.13491208655302741918"
        assert post(client, event(message), secret="incorrect").status_code == 403
        assert client.post(WEBHOOK, content=b"#" * (1024 * 1024 + 1)).status_code == 413
        assert post(client, event(message, business="9")).status_code == 200
        assert post(client, event(message, phone="9")).status_code == 200
        assert post(client, event()).status_code == 200
        with history.sessions() as session:
            assert session.scalar(select(func.count()).select_from(Message)) == 0
        assert post(client, event(message)).status_code == 200
        assert post(client, event(message)).status_code == 200

    with TestClient(
        create_app(history_database=history, whatsapp_settings=CONFIG)
    ) as restarted:
        auth = login(restarted, CONFIG.owner)
        items = restarted.get("/api/v1/messages", headers=auth).json()["items"]
        assert len(items) == 1
        detail = restarted.get(
            f"/api/v1/messages/{items[0]['id']}", headers=auth
        ).json()
        assert detail["sender"] == "US.13491208655302741918"
        assert detail["content"] == "Message de vérification fictif"
        assert detail["content_state"] == "content_available"
        with history.sessions() as session:
            assert (
                session.scalar(select(Message.content_ciphertext)) != detail["content"]
            )
            assert session.scalar(select(func.count()).select_from(ProcessingJob)) == 1


def test_media_is_only_available_to_the_owner(history, monkeypatch):
    data = b"media de test"
    requests = []

    def remote(request):
        requests.append(request)
        assert request.headers["Authorization"] == f"Bearer {CONFIG.media_token}"
        if request.url.host == "graph.facebook.com":
            assert request.url.path.endswith("/7890")
            assert request.url.params["phone_number_id"] == CONFIG.phone_id
            return streamed(
                json.dumps(
                    {
                        "url": MEDIA_URL,
                        "file_size": str(len(data)),
                        "sha256": base64.b64encode(sha256(data).digest()).decode(),
                    }
                ).encode()
            )
        assert str(request.url) == MEDIA_URL
        return streamed(data)

    with TestClient(
        create_app(history_database=history, whatsapp_settings=CONFIG)
    ) as client:
        real_client = httpx.Client
        monkeypatch.setattr(
            "app.history_api.httpx.Client",
            lambda **options: real_client(
                transport=httpx.MockTransport(remote), **options
            ),
        )
        audio = incoming(
            "audio",
            {"id": "7890", "mime_type": "audio/ogg", "url": "https://example.invalid"},
        )
        assert post(client, event(audio)).status_code == 200
        owner_auth = login(client, CONFIG.owner)
        note = client.get("/api/v1/messages", headers=owner_auth).json()["items"][0]
        detail = client.get(f"/api/v1/messages/{note['id']}", headers=owner_auth).json()
        assert detail["kind"] == "voice" and detail["content_state"] == "missing"
        url = detail["attachments"][0]["download_url"]
        assert "7890" not in url
        assert client.get(url, headers=login(client, "other-owner")).status_code == 404
        assert not requests
        downloaded = client.get(url, headers=owner_auth)
        assert downloaded.content == data
        assert downloaded.headers["content-type"] == "application/octet-stream"
        assert downloaded.headers["x-content-type-options"] == "nosniff"
        assert len(requests) == 2


@pytest.mark.parametrize(
    "failure", ["host", "redirect", "digest", "expired", "offline"]
)
def test_unsafe_or_unavailable_media_is_rejected(failure):
    hosts = []

    def remote(request):
        hosts.append(request.url.host)
        if failure == "offline":
            raise httpx.ConnectError("Réseau fictif indisponible")
        if request.url.host == "graph.facebook.com":
            if failure == "expired":
                return streamed(b"{}", 404)
            return streamed(
                json.dumps(
                    {
                        "url": "https://example.invalid/media"
                        if failure == "host"
                        else MEDIA_URL,
                        "file_size": 3,
                        "sha256": sha256(b"abc").hexdigest(),
                    }
                ).encode()
            )
        if failure == "redirect":
            return streamed(b"", 302, {"Location": "https://example.invalid/media"})
        return streamed(b"xyz")

    with (
        httpx.Client(transport=httpx.MockTransport(remote)) as client,
        pytest.raises(WhatsAppError) as error,
    ):
        fetch_business_media(client, CONFIG, "7890")
    assert error.value.status == (404 if failure == "expired" else 502)
    assert hosts == (
        ["graph.facebook.com", "lookaside.fbsbx.com"]
        if failure in {"redirect", "digest"}
        else ["graph.facebook.com"]
    )


def test_webhook_is_disabled_in_demo(history):
    with TestClient(
        create_app(
            history_database=history, whatsapp_settings=CONFIG, inbound_webhooks=False
        )
    ) as client:
        assert client.get(WEBHOOK).status_code == 404
        assert (
            post(
                client, event(incoming("text", {"body": "Message de test"}))
            ).status_code
            == 404
        )
