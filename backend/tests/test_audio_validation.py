import wave

import pytest

from app.audio_validation import AudioValidationError, validate_extension


def test_allowed_extensions():
    assert validate_extension("voice.opus") == ".opus"
    assert validate_extension("VOICE.MP3") == ".mp3"


@pytest.mark.parametrize("name", ["evil.exe", "abc", "script.py", None])
def test_disallowed_extensions(name):
    with pytest.raises(AudioValidationError):
        validate_extension(name)


def test_faster_whisper_decodes_wav_with_installed_pyav(tmp_path):
    from faster_whisper.audio import decode_audio

    path = tmp_path / "voice.wav"
    with wave.open(str(path), "wb") as audio:
        audio.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\x01\x00" * 4000)

    decoded = decode_audio(str(path), sampling_rate=16000)

    assert decoded.shape == (8000,)
    assert decoded.any()
