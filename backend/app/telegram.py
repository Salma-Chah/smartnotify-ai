"""Relie les vocaux d'un bot privé Telegram au moteur Whisper local."""

import re
from collections.abc import Callable
from io import BytesIO
from secrets import compare_digest, token_hex
from time import sleep
from typing import Any
from urllib.parse import quote

import httpx
from cryptography.fernet import InvalidToken
from sqlalchemy.exc import SQLAlchemyError

from app.audio_validation import AudioValidationError, inspect_audio_info
from app.config import Settings
from app.models import VoiceRecording
from app.schemas import TranscriptionResult
from app.telegram_history import TelegramHistory, TelegramHistoryError, telegram_time
from app.transcription import TranscriptionUnavailableError, WhisperService


class TelegramError(RuntimeError):
    def __init__(self, message: str, *, status: int = 0, retry_after: int = 5) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after

    @property
    def retryable(self) -> bool:
        return self.status in {0, 429} or self.status >= 500


class TelegramAPI:
    def __init__(self, token: str, client: httpx.Client) -> None:
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
            raise ValueError("Format du jeton Telegram invalide.")
        self._token = token
        self._client = client
        self.bot_id: str | None = None

    def _call(self, method: str, **parameters: Any) -> Any:
        try:
            response = self._client.post(f"/bot{self._token}/{method}", json=parameters)
        except httpx.TransportError:
            raise TelegramError("Telegram est inaccessible.") from None
        try:
            payload = response.json()
        except ValueError:
            raise TelegramError(
                "Réponse Telegram illisible.", status=response.status_code
            ) from None
        if not isinstance(payload, dict):
            raise TelegramError("Réponse Telegram inattendue.")
        if response.is_success and payload.get("ok") is True and "result" in payload:
            return payload["result"]

        status = payload.get("error_code", response.status_code)
        if type(status) is not int:
            status = response.status_code
        details = payload.get("parameters")
        retry_after = details.get("retry_after") if isinstance(details, dict) else None
        message = {
            401: "Jeton Telegram refusé. Vérifie le jeton dans BotFather.",
            409: "Telegram signale un autre récepteur pour ce bot. Arrête-le avant de relancer.",
            429: "Telegram limite temporairement la fréquence des requêtes.",
        }.get(status, "Telegram a refusé la requête.")
        delay = retry_after if type(retry_after) is int and retry_after > 0 else 5
        raise TelegramError(message, status=status, retry_after=delay)

    def check(self) -> str:
        bot = self._call("getMe")
        username = bot.get("username", "")
        if bot.get("is_bot") is not True or not re.fullmatch(
            r"[A-Za-z0-9_]+", username
        ):
            raise TelegramError("Identité du bot Telegram inattendue.")
        if self._call("getWebhookInfo").get("url"):
            raise TelegramError(
                "Ce bot a déjà un webhook. Utilise le jeton d'un bot dédié.", status=409
            )
        bot_id = bot.get("id")
        if type(bot_id) is int and bot_id > 0:
            self.bot_id = str(bot_id)
        return username

    def updates(self, offset: int | None) -> list[dict[str, Any]]:
        parameters: dict[str, Any] = {
            "timeout": 25,
            "limit": 20,
            "allowed_updates": ["message"],
        }
        if offset is not None:
            parameters["offset"] = offset
        return self._call("getUpdates", **parameters)

    def download_voice(self, file_id: str, audio: BytesIO, *, max_bytes: int) -> None:
        file = self._call("getFile", file_id=file_id)
        if (file.get("file_size") or 0) > max_bytes:
            raise AudioValidationError("Vocal trop volumineux (limite de 10 Mio).")
        path = file.get("file_path")
        if not isinstance(path, str) or any(
            part in {"", ".", ".."} for part in path.split("/")
        ):
            raise AudioValidationError("Le fichier du vocal est indisponible.")
        download_url = f"/file/bot{self._token}/{quote(path, safe='/')}"
        try:
            with self._client.stream(
                "GET", download_url, headers={"Accept-Encoding": "identity"}
            ) as response:
                if not response.is_success:
                    raise TelegramError(
                        "Téléchargement du vocal indisponible.",
                        status=response.status_code,
                    )
                if (
                    response.headers.get("Content-Encoding", "identity").lower()
                    != "identity"
                ):
                    raise AudioValidationError(
                        "Format de transfert du vocal inattendu."
                    )
                for chunk in response.iter_raw(chunk_size=64 * 1024):
                    if audio.tell() + len(chunk) > max_bytes:
                        raise AudioValidationError(
                            "Vocal trop volumineux (limite de 10 Mio)."
                        )
                    audio.write(chunk)
        except httpx.TransportError:
            raise TelegramError("Téléchargement interrompu.") from None
        if audio.tell() == 0:
            raise AudioValidationError("Telegram a fourni un vocal vide.")
        audio.seek(0)


def private_sender(message: dict[str, Any]) -> int | None:
    chat = message.get("chat", {})
    sender = message.get("from", {})
    chat_id = chat.get("id")
    if (
        chat.get("type") == "private"
        and type(chat_id) is int
        and chat_id > 0
        and sender.get("id") == chat_id
        and sender.get("is_bot") is False
        and not any(
            key in message for key in ("forward_origin", "via_bot", "sender_chat")
        )
    ):
        return chat_id
    return None


class TelegramVoiceConnector:
    def __init__(
        self,
        api: TelegramAPI,
        settings: Settings,
        whisper: WhisperService,
        *,
        chat_id: int | None = None,
        language: str | None = None,
        history: TelegramHistory | None = None,
        output: Callable[[str], None] = print,
    ) -> None:
        self.api = api
        self.settings = settings
        self.whisper = whisper
        self.history = history
        self.chat_id = history.chat_id() if history is not None else chat_id
        self.language = language
        self.output = output
        self._offset: int | None = None
        self._pairing_message = ""

    def start_pairing(self) -> None:
        self._pairing_message = f"/lier {token_hex(8)}"
        self.output(
            "Envoie cette commande en privé au bot pour associer ta conversation :"
        )
        self.output(self._pairing_message)
        if self.history is not None:
            self.output(
                "Tes vocaux directs et leurs transcriptions seront enregistrés chiffrés dans l’historique local."
            )
        else:
            self.output(
                "Tu peux ensuite lui envoyer tes propres vocaux pour les transcrire ici avec Whisper."
            )

    def poll_once(self) -> None:
        updates = self.api.updates(self._offset)
        if not updates:
            # Le dernier lot a été confirmé. Telegram peut réattribuer des identifiants après une longue inactivité.
            self._offset = None
            return
        for update in sorted(updates, key=lambda item: item["update_id"]):
            update_id = update["update_id"]
            if self._offset is not None and update_id < self._offset:
                continue
            self._handle_message(update.get("message", {}))
            self._offset = update_id + 1

    def _handle_message(self, message: dict[str, Any]) -> None:
        sender = private_sender(message)
        if sender is None:
            return

        text = message.get("text", "")
        if self.chat_id is None:
            if (
                self._pairing_message
                and isinstance(text, str)
                and compare_digest(text.encode(), self._pairing_message.encode())
            ):
                if self.history is not None:
                    self.history.pair(sender)
                self.chat_id = sender
                self._pairing_message = ""
                self.output(
                    "Conversation privée associée. Envoie un vocal. /delier pour retirer l'accès."
                )
            return
        if sender != self.chat_id:
            return
        if text == "/delier":
            if self.history is not None:
                self.history.unpair(sender)
            self.chat_id = None
            self.output("Conversation dissociée.")
            self.start_pairing()
            return
        if voice := message.get("voice"):
            self._handle_voice(
                voice, sender, message.get("message_id"), message.get("date")
            )
            return
        if self.history is None:
            return
        message_id = message.get("message_id")
        if type(message_id) is not int or message_id <= 0:
            return
        received_at = telegram_time(message.get("date"))
        if document := message.get("document"):
            file_id = document.get("file_id")
            if isinstance(file_id, str) and file_id:
                size = document.get("file_size") or 0
                if type(size) is int and 0 <= size <= self.settings.max_upload_bytes:
                    self.history.save_media(
                        sender,
                        message_id,
                        received_at=received_at,
                        file_id=file_id,
                        media_type=document.get("mime_type")
                        or "application/octet-stream",
                        filename=document.get("file_name"),
                        size_bytes=size,
                        caption=message.get("caption"),
                    )
            return
        if photos := message.get("photo"):
            if isinstance(photos, list) and photos:
                best = max(
                    (p for p in photos if isinstance(p, dict)),
                    key=lambda p: p.get("file_size") or 0,
                    default=None,
                )
                file_id = best.get("file_id") if best else None
                size = (best.get("file_size") or 0) if best else 0
                if (
                    isinstance(file_id, str)
                    and file_id
                    and type(size) is int
                    and 0 <= size <= self.settings.max_upload_bytes
                ):
                    self.history.save_media(
                        sender,
                        message_id,
                        received_at=received_at,
                        file_id=file_id,
                        media_type="image/jpeg",
                        filename=f"telegram-photo-{message_id}.jpg",
                        size_bytes=size,
                        caption=message.get("caption"),
                    )
            return
        if isinstance(text, str) and text.strip() and not text.strip().startswith("/"):
            self.history.save_text(
                sender, message_id, received_at=received_at, text=text
            )

    def _handle_voice(
        self, voice: dict[str, Any], chat_id: int, message_id: object, sent_at: object
    ) -> None:
        if self.history is not None:
            if type(message_id) is not int or message_id <= 0:
                return
            existing = self.history.find(chat_id, message_id)
            if existing is not None:
                if existing.transcribed_at is None:
                    self._resume_voice(chat_id, existing)
                return
        file_id = voice.get("file_id")
        if not isinstance(file_id, str) or not file_id:
            return
        try:
            if (voice.get("file_size") or 0) > self.settings.max_upload_bytes:
                raise AudioValidationError("Vocal trop volumineux (limite de 10 Mio).")
            if (voice.get("duration") or 0) > self.settings.max_audio_seconds:
                raise AudioValidationError("Vocal trop long (limite de 180 secondes).")
            with BytesIO() as audio:
                self.api.download_voice(
                    file_id, audio, max_bytes=self.settings.max_upload_bytes
                )
                info = inspect_audio_info(
                    audio, max_duration_seconds=self.settings.max_audio_seconds
                )
                recording = None
                if self.history is not None:
                    recording = self.history.save(
                        chat_id,
                        message_id,
                        received_at=telegram_time(sent_at),
                        audio=audio.getvalue(),
                        info=info,
                    )
                    if recording.transcribed_at is not None:
                        return
                audio.seek(0)
                result = self.whisper.transcribe(
                    audio,
                    language=self.language,
                    duration_seconds=info.duration_seconds,
                )
                if recording is not None:
                    self.history.finish(chat_id, recording.id, result)
        except AudioValidationError as exc:
            self.output(str(exc))
            return
        except TelegramError as exc:
            if exc.status not in {400, 403, 404}:
                raise
            self.output(
                "Vocal indisponible sur Telegram. Tu peux l'enregistrer à nouveau."
            )
            return

        self._show_transcription(result)

    def _resume_voice(self, chat_id: int, recording: VoiceRecording) -> None:
        with BytesIO(self.history.read_audio(chat_id, recording.id)) as audio:
            result = self.whisper.transcribe(
                audio,
                language=self.language,
                duration_seconds=recording.duration_seconds,
            )
        self.history.finish(chat_id, recording.id, result)
        self._show_transcription(result)

    def _show_transcription(self, result: TranscriptionResult) -> None:
        text = "".join(char if char.isprintable() else " " for char in result.text)
        self.output(
            f"\nVocal Telegram · {result.language} · {result.duration_seconds:.1f} s"
        )
        self.output(text or "Aucun texte reconnu.")
        for warning in result.warnings:
            self.output(f"À vérifier : {warning}")
        if self.history is not None:
            self.output("Vocal enregistré dans l’historique local.")

    def run(self) -> None:
        if self.chat_id is None:
            self.start_pairing()
        elif self.history is not None:
            self.output("Conversation privée déjà associée. L’historique est actif.")
        while True:
            try:
                if self.history is not None and self.chat_id is not None:
                    pending = self.history.next_pending(self.chat_id)
                    if pending is not None:
                        self._resume_voice(self.chat_id, pending)
                        continue
                self.poll_once()
            except TelegramError as exc:
                if not exc.retryable:
                    raise
                self.output(f"{exc} Nouvelle tentative dans {exc.retry_after} s.")
                sleep(exc.retry_after)
            except (
                SQLAlchemyError,
                InvalidToken,
                TelegramHistoryError,
                TranscriptionUnavailableError,
            ):
                if self.history is None:
                    raise
                self.output(
                    "Historique ou transcription indisponible. Nouvelle tentative dans 15 s."
                )
                sleep(15)
