import json
import wave
from io import BytesIO
from types import SimpleNamespace

import httpx
import pytest

from app.audio_validation import AudioValidationError
from app.config import Settings
from app.telegram import TelegramAPI, TelegramError, TelegramVoiceConnector
from app.transcription import WhisperService

TOKEN = "12345:fake-token-only"


def private_message(chat_id, **content):
    return {
        "chat": {"type": "private", "id": chat_id},
        "from": {"id": chat_id, "is_bot": False},
        **content,
    }


def make_client(handler):
    return httpx.Client(
        base_url="https://api.telegram.org", transport=httpx.MockTransport(handler)
    )


def response(result):
    return httpx.Response(200, json={"ok": True, "result": result})


def fake_whisper(settings, language=None):
    def transcribe(audio, **kwargs):
        assert audio.read(4) == b"RIFF"
        assert kwargs["language"] == language
        return iter(
            [SimpleNamespace(start=0, end=0.5, text="Bonjour")]
        ), SimpleNamespace(
            language="fr",
            language_probability=0.99,
        )

    return WhisperService(
        settings, model_loader=lambda **_: SimpleNamespace(transcribe=transcribe)
    )


@pytest.mark.parametrize("language", [None, "fr"])
def test_only_paired_private_voice_reaches_whisper(monkeypatch, language):
    monkeypatch.setattr("app.telegram.token_hex", lambda _: "code-local")
    voice = {"file_id": "voice-id", "duration": 1}
    payloads = [
        private_message(42, voice=voice),
        private_message(42, text="/lier code-local"),
        private_message(77, voice=voice),
        private_message(42, voice=voice, forward_origin={"type": "user"}),
        private_message(42, voice=voice, chat={"type": "group", "id": 42}),
        private_message(42, voice=voice),
        private_message(42, text="/delier"),
        private_message(42, voice=voice),
    ]
    wave_file = BytesIO()
    with wave.open(wave_file, "wb") as audio:
        audio.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\x01\x00" * 4000)
    poll_requests = []
    downloads = []

    def handler(request):
        if request.url.path.endswith("/getUpdates"):
            poll_requests.append(json.loads(request.content))
            if "offset" not in poll_requests[-1]:
                return response(
                    [
                        {"update_id": i, "message": message}
                        for i, message in enumerate(payloads, 1)
                    ]
                )
            return response([])
        if request.url.path.endswith("/getFile"):
            downloads.append(json.loads(request.content)["file_id"])
            return response({"file_path": "voice/file_0.oga"})
        assert request.url.path == f"/file/bot{TOKEN}/voice/file_0.oga"
        assert request.method == "GET"
        return httpx.Response(200, stream=httpx.ByteStream(wave_file.getvalue()))

    output = []
    settings = Settings()
    with make_client(handler) as client:
        connector = TelegramVoiceConnector(
            TelegramAPI(TOKEN, client),
            settings,
            fake_whisper(settings, language),
            language=language,
            output=output.append,
        )
        connector.start_pairing()
        connector.poll_once()
        connector.poll_once()
    assert downloads == ["voice-id"]
    assert poll_requests[0]["allowed_updates"] == ["message"]
    assert poll_requests[1]["offset"] == 9
    assert output.count("Bonjour") == 1
    assert connector.chat_id is None


def test_transport_failure_leaves_voice_pending():
    messages = [
        {"update_id": 10, "message": private_message(42, text="Bonjour")},
        {
            "update_id": 11,
            "message": private_message(42, voice={"file_id": "voice-id"}),
        },
    ]
    offsets = []

    def handler(request):
        if request.url.path.endswith("/getUpdates"):
            offsets.append(json.loads(request.content).get("offset"))
            return response(messages if len(offsets) == 1 else messages[1:])
        raise httpx.ReadTimeout(f"Sensitive URL: {request.url}", request=request)

    settings = Settings()
    with make_client(handler) as client:
        connector = TelegramVoiceConnector(
            TelegramAPI(TOKEN, client), settings, fake_whisper(settings), chat_id=42
        )
        for _ in range(2):
            with pytest.raises(TelegramError, match="inaccessible") as error:
                connector.poll_once()
            assert TOKEN not in str(error.value)
    assert offsets == [None, 11]


def test_stream_download_is_bounded_even_without_file_size():
    def handler(request):
        if request.url.path.endswith("/getFile"):
            return response({"file_path": "voice/file_0.oga"})
        return httpx.Response(200, stream=httpx.ByteStream(b"a" * 100))

    with make_client(handler) as client, BytesIO() as audio:
        with pytest.raises(AudioValidationError, match="volumineux"):
            TelegramAPI(TOKEN, client).download_voice("voice-id", audio, max_bytes=50)
        assert not audio.getvalue()


def test_check_rejects_existing_webhook_without_changing_it():
    methods = []

    def handler(request):
        method = request.url.path.split("/")[-1]
        methods.append(method)
        if method == "getMe":
            return response({"is_bot": True, "username": "SmartNotifyTestBot"})
        return response({"url": "https://example.org/active-webhook"})

    with (
        make_client(handler) as client,
        pytest.raises(TelegramError, match="webhook") as error,
    ):
        TelegramAPI(TOKEN, client).check()
    assert error.value.status == 409
    assert methods == ["getMe", "getWebhookInfo"]


def test_rate_limit_is_honored_without_disclosing_response_details():
    def handler(request):
        return httpx.Response(
            429,
            json={
                "ok": False,
                "error_code": 429,
                "description": TOKEN,
                "parameters": {"retry_after": 17},
            },
        )

    with make_client(handler) as client, pytest.raises(TelegramError) as error:
        TelegramAPI(TOKEN, client).updates(None)
    assert error.value.retryable
    assert error.value.retry_after == 17
    assert TOKEN not in str(error.value)
