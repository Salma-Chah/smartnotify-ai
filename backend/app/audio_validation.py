"""Validation des fichiers audio avant tout chargement dans Whisper.

La vérification ne se limite pas à l'extension/MIME déclaré par le client :
PyAV/FFmpeg inspecte le conteneur. Validation par métadonnées (prototype),
à renforcer par limites de ressources isolées pour une exposition publique.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

ALLOWED_SUFFIXES = {".wav", ".mp3", ".ogg", ".opus", ".m4a", ".mp4", ".webm", ".flac"}
AUDIO_EXTENSIONS = {
    "audio/ogg": "ogg",
    "audio/wav": "wav",
    "audio/mpeg": "mp3",
    "audio/mp4": "m4a",
    "audio/webm": "webm",
    "audio/flac": "flac",
}
_CONTAINER_MEDIA_TYPES = {
    "ogg": "audio/ogg",
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "webm": "audio/webm",
    "flac": "audio/flac",
}


@dataclass(frozen=True)
class AudioInfo:
    duration_seconds: float
    media_type: str


class AudioValidationError(ValueError):
    """Fichier audio non conforme aux limites autorisées."""


def validate_extension(filename: str | None) -> str:
    extension = Path(filename or "").suffix.lower()
    if extension not in ALLOWED_SUFFIXES:
        raise AudioValidationError(
            "Format non autorisé. Utiliser wav, mp3, ogg, opus, m4a, mp4, webm ou flac."
        )
    return extension


def inspect_audio(path: Path | BinaryIO, *, max_duration_seconds: float) -> float:
    return inspect_audio_info(
        path, max_duration_seconds=max_duration_seconds
    ).duration_seconds


def inspect_audio_info(
    path: Path | BinaryIO, *, max_duration_seconds: float
) -> AudioInfo:
    """Vérifie que le fichier comporte un flux audio et une durée exploitable.

    Échec fermé : les médias sans durée vérifiable sont refusés pour éviter de
    décoder à l'aveugle un flux potentiellement excessif.
    """
    try:
        import av  # embarqué comme dépendance de faster-whisper
    except ImportError as exc:
        raise RuntimeError("PyAV absent. Installer backend/requirements.txt") from exc

    try:
        source = str(path) if isinstance(path, Path) else path
        with av.open(source, mode="r") as container:
            audio_streams = [s for s in container.streams if s.type == "audio"]
            if not audio_streams:
                raise AudioValidationError("Aucun flux audio valide détecté.")

            duration = None
            if container.duration is not None and container.duration > 0:
                duration = float(container.duration / av.time_base)
            if duration is None:
                stream = audio_streams[0]
                if stream.duration is not None and stream.time_base is not None:
                    duration = float(stream.duration * stream.time_base)

            if duration is None or duration <= 0:
                raise AudioValidationError("Durée audio inconnue : fichier refusé.")
            if duration > max_duration_seconds:
                raise AudioValidationError(
                    f"Audio trop long ({duration:.1f} s). Limite : {max_duration_seconds:.0f} s."
                )
            media_type = "application/octet-stream"
            if all(stream.type == "audio" for stream in container.streams):
                for name in container.format.name.split(","):
                    if name in _CONTAINER_MEDIA_TYPES:
                        media_type = _CONTAINER_MEDIA_TYPES[name]
                        break
            return AudioInfo(duration, media_type)
    except AudioValidationError:
        raise
    except Exception as exc:
        # ne pas afficher les chemins internes ni le contenu des fichiers
        raise AudioValidationError("Fichier audio illisible ou corrompu.") from exc
