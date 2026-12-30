"""Transcription Whisper CPU INT8 : chargement tardif et un seul job à la fois.

Aucun envoi de message, aucune sauvegarde de transcription ni appel à un LLM.
"""

import gc
from collections.abc import Callable
from pathlib import Path
from typing import Any, BinaryIO

from app.config import Settings
from app.model_slot import model_slot
from app.schemas import TranscriptionResult, TranscriptionSegment


class TranscriptionBusyError(RuntimeError):
    """Une transcription est déjà en cours."""


class TranscriptionUnavailableError(RuntimeError):
    """Le moteur de transcription ne peut pas démarrer."""


def load_whisper_model(*, model_size: str, cpu_threads: int) -> Any:
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise TranscriptionUnavailableError(
            "faster-whisper n'est pas installé. Voir backend/requirements.txt."
        ) from exc
    return WhisperModel(
        model_size,
        device="cpu",
        compute_type="int8",
        cpu_threads=cpu_threads,
        num_workers=1,
    )


class WhisperService:
    def __init__(
        self,
        settings: Settings,
        *,
        model_loader: Callable[..., Any] = load_whisper_model,
        beam_size: int = 1,
    ) -> None:
        self.settings = settings
        self._model_loader = model_loader
        self._beam_size = beam_size

    def transcribe(
        self, path: Path | BinaryIO, *, language: str | None, duration_seconds: float
    ) -> TranscriptionResult:
        if language not in {None, "fr", "en", "ar"}:
            raise ValueError("Langue non prise en charge dans ce prototype.")

        with model_slot() as acquired:
            if not acquired:
                raise TranscriptionBusyError(
                    "Un traitement IA est déjà en cours. Réessayer."
                )
            return self._transcribe(
                path, language=language, duration_seconds=duration_seconds
            )

    def _transcribe(
        self, path: Path | BinaryIO, *, language: str | None, duration_seconds: float
    ) -> TranscriptionResult:
        model = None
        try:
            try:
                model = self._model_loader(
                    model_size=self.settings.model_size,
                    cpu_threads=self.settings.cpu_threads,
                )
                source = str(path) if isinstance(path, Path) else path
                segments_generator, info = model.transcribe(
                    source,
                    language=language,
                    task="transcribe",  # ne traduit pas automatiquement en anglais
                    beam_size=self._beam_size,
                    condition_on_previous_text=False,
                    vad_filter=False,  # pas de second modèle supplémentaire
                )
                # Il faut itérer le générateur : le décodage commence ici.
                segments = [
                    TranscriptionSegment(
                        start=max(0, float(s.start)),
                        end=max(0, float(s.end)),
                        text=str(s.text).strip(),
                    )
                    for s in segments_generator
                ]
            except TranscriptionBusyError:
                raise
            except TranscriptionUnavailableError:
                raise
            except Exception as exc:
                raise TranscriptionUnavailableError(
                    "Échec de la transcription. Vérifier le modèle et le fichier audio."
                ) from exc

            text = " ".join(s.text for s in segments if s.text).strip()
            detected_lang = str(getattr(info, "language", language or "unknown"))
            probability = float(getattr(info, "language_probability", 0.0))
            probability = max(0.0, min(1.0, probability))
            warnings: list[str] = []
            if not text:
                warnings.append(
                    "Transcription vide : silence, bruit ou audio illisible."
                )
            if probability < 0.6:
                warnings.append(
                    "Langue incertaine ; vérifier manuellement la transcription."
                )
            if detected_lang not in {"fr", "en", "ar"}:
                warnings.append("Langue détectée hors des trois langues cibles.")

            return TranscriptionResult(
                text=text,
                language=detected_lang,
                language_probability=probability,
                duration_seconds=duration_seconds,
                segments=segments,
                requires_review=bool(warnings),
                warnings=warnings,
                model=self.settings.model_size,
            )
        finally:
            # Déchargement après chaque requête : priorité à la mémoire sur la latence.
            del model
            gc.collect()
