from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.transcription import TranscriptionBusyError, WhisperService


class FakeModel:
    def __init__(self, beam_size):
        self.beam_size = beam_size

    def transcribe(self, _path, **kwargs):
        assert kwargs["task"] == "transcribe"
        assert kwargs["beam_size"] == self.beam_size
        return (
            iter([
                SimpleNamespace(start=0.0, end=0.8, text="Bonjour"),
                SimpleNamespace(start=0.8, end=1.5, text=" tout le monde"),
            ]),
            SimpleNamespace(language="fr", language_probability=0.96),
        )


@pytest.mark.parametrize("beam_size", [1, 5])
def test_whisper_concatenates_segments_without_real_model(beam_size):
    service = WhisperService(
        Settings(), model_loader=lambda **_: FakeModel(beam_size), beam_size=beam_size,
    )
    result = service.transcribe(Path("fake.wav"), language="fr", duration_seconds=1.5)
    assert result.text == "Bonjour tout le monde"
    assert result.language == "fr"
    assert not result.requires_review
    assert len(result.segments) == 2


def test_low_confidence_requires_review():
    class LowConfidenceModel:
        def transcribe(self, *_a, **_kw):
            return iter([]), SimpleNamespace(language="ar", language_probability=0.2)

    service = WhisperService(Settings(), model_loader=lambda **_: LowConfidenceModel())
    result = service.transcribe(Path("fake.wav"), language=None, duration_seconds=1)
    assert result.requires_review
    assert result.text == ""
    assert len(result.warnings) >= 2


def test_reject_invalid_language():
    service = WhisperService(Settings(), model_loader=lambda **_: FakeModel())
    with pytest.raises(ValueError):
        service.transcribe(Path("fake.wav"), language="es", duration_seconds=1)


def test_only_one_job_at_a_time():
    entered = Event()
    release = Event()

    class BlockingModel:
        def transcribe(self, *_args, **_kwargs):
            entered.set()
            assert release.wait(timeout=5)
            return iter([]), SimpleNamespace(language="en", language_probability=1.0)

    service = WhisperService(Settings(), model_loader=lambda **_: BlockingModel())
    task = Thread(target=lambda: service.transcribe(Path("a.wav"), language=None, duration_seconds=1))
    task.start()
    assert entered.wait(timeout=5)
    try:
        with pytest.raises(TranscriptionBusyError):
            service.transcribe(Path("b.wav"), language=None, duration_seconds=1)
    finally:
        release.set()
        task.join(timeout=5)
