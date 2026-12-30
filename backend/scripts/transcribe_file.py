"""CLI : python scripts/transcribe_file.py <chemin_audio> --language auto"""

import argparse
import sys
from pathlib import Path

# Exécutable depuis le dossier backend/ sans installation du paquet.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.audio_validation import AudioValidationError, inspect_audio, validate_extension
from app.config import Settings
from app.transcription import WhisperService


def main() -> int:
    parser = argparse.ArgumentParser(description="Transcrire un vocal local avec faster-whisper (CPU INT8).")
    parser.add_argument("audio", type=Path, help="Chemin du fichier .ogg, .mp3, .wav, etc.")
    parser.add_argument("--language", choices=["auto", "fr", "en", "ar"], default="auto")
    args = parser.parse_args()

    settings = Settings.from_env()
    path: Path = args.audio.expanduser().resolve()
    if not path.is_file():
        parser.error("Fichier audio introuvable.")
    try:
        validate_extension(path.name)
        if path.stat().st_size > settings.max_upload_bytes:
            raise AudioValidationError("Fichier audio trop volumineux (max. 10 Mo).")
        duration = inspect_audio(path, max_duration_seconds=settings.max_audio_seconds)
        result = WhisperService(settings).transcribe(
            path, language=None if args.language == "auto" else args.language,
            duration_seconds=duration,
        )
    except (AudioValidationError, RuntimeError, ValueError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1

    print(f"Langue détectée : {result.language} ({result.language_probability:.0%})")
    print(f"Durée : {result.duration_seconds:.1f} s")
    print(f"Transcription : {result.text}")
    if result.requires_review:
        print("À vérifier : " + " | ".join(result.warnings))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
