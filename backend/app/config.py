"""Configuration locale - aucun secret codé en dur."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    api_key: str = ""
    model_size: str = "tiny"  # multilingual tiny (fr/en/ar), not tiny.en
    cpu_threads: int = 2
    max_upload_bytes: int = 10 * 1024 * 1024
    max_audio_seconds: float = 180.0

    @classmethod
    def from_env(cls, *, default_model: str = "tiny") -> "Settings":
        model_size = os.getenv("SMARTNOTIFY_WHISPER_MODEL", default_model)
        if model_size not in {"tiny", "base", "small"}:
            raise ValueError("SMARTNOTIFY_WHISPER_MODEL must be 'tiny', 'base' or 'small'.")
        threads = int(os.getenv("SMARTNOTIFY_CPU_THREADS", "2"))
        if not 1 <= threads <= 8:
            raise ValueError("SMARTNOTIFY_CPU_THREADS must be between 1 and 8.")
        return cls(
            api_key=os.getenv("SMARTNOTIFY_API_KEY", ""),
            model_size=model_size,
            cpu_threads=threads,
        )
