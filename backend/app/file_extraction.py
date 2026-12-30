"""Secure local multimodal file validation and extraction (PDF, Image/OCR, Audio, Text)."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from time import monotonic
from typing import Literal

from PIL import Image, ImageOps, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.audio_validation import (
    ALLOWED_SUFFIXES as AUDIO_EXTENSIONS,
)
from app.audio_validation import (
    AudioValidationError,
    inspect_audio_info,
    validate_extension,
)
from app.config import Settings
from app.model_slot import model_slot
from app.transcription import (
    TranscriptionBusyError,
    TranscriptionUnavailableError,
    WhisperService,
)

EXTRACTOR_VERSION = "extract-v1"
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 25
MAX_OCR_PAGES = 5
MAX_IMAGE_PIXELS = 25_000_000
MAX_IMAGE_DIM = 6_000
MAX_EXTRACTED_CHARS = 100_000
OCR_TIMEOUT_SECONDS = 15

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

FORBIDDEN_EXTENSIONS = {
    ".exe",
    ".dll",
    ".bat",
    ".cmd",
    ".ps1",
    ".sh",
    ".js",
    ".vbs",
    ".msi",
    ".zip",
    ".rar",
    ".7z",
    ".gz",
    ".tar",
    ".jar",
    ".apk",
    ".html",
    ".htm",
    ".svg",
    ".docm",
    ".xlsm",
}
DANGEROUS_SIGNATURES = (
    b"MZ",
    b"\x7fELF",
    b"\xfe\xed\xfa",
    b"PK\x03\x04",
    b"Rar!\x1a\x07",
    b"\x1f\x8b",
    b"7z\xbc\xaf\x27\x1c",
)

Modality = Literal["pdf", "image", "audio", "text"]
ExtractionState = Literal[
    "pending",
    "processing",
    "extracted",
    "partial",
    "missing",
    "failed",
    "unsupported",
]


class FileValidationError(ValueError):
    """Raised when an uploaded or downloaded file fails security/format validation."""


@dataclass(frozen=True)
class ValidatedFile:
    modality: Modality
    media_type: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class ExtractionOutcome:
    modality: Modality
    state: ExtractionState
    text: str = ""
    provenance: tuple[dict[str, object], ...] = ()
    language: str | None = None
    confidence: float | None = None
    page_count: int | None = None
    duration_seconds: float | None = None
    error_code: str | None = None
    latency_ms: int = 0
    warnings: tuple[str, ...] = field(default_factory=tuple)


OcrCallable = Callable[[bytes, str], tuple[str, float | None]]


def _detect_magic(data: bytes) -> tuple[Modality, str] | None:
    if data.startswith(b"%PDF-"):
        return "pdf", "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image", "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image", "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image", "image/webp"
    return None


def validate_file_bytes(
    data: bytes,
    *,
    filename: str | None = None,
    declared_mime: str | None = None,
    max_bytes: int = MAX_FILE_BYTES,
) -> ValidatedFile:
    """Validate size, extension, magic bytes and reject unsafe/inconsistent files."""
    if not data:
        raise FileValidationError("Le fichier fourni est vide.")
    if len(data) > max_bytes:
        raise FileValidationError("Fichier trop volumineux (limite de 10 Mio).")

    ext = Path(filename or "").suffix.lower()
    if ext in FORBIDDEN_EXTENSIONS:
        raise FileValidationError("Type de fichier interdit pour des raisons de sécurité.")
    for sig in DANGEROUS_SIGNATURES:
        if data.startswith(sig):
            raise FileValidationError(
                "Archive ou exécutable refusé pour des raisons de sécurité."
            )

    digest = sha256(data).hexdigest()
    magic = _detect_magic(data)
    mime = (declared_mime or "").split(";")[0].strip().lower()

    if magic is not None:
        modality, canonical_mime = magic
        if ext and (
            (modality == "pdf" and ext != ".pdf")
            or (modality == "image" and ext not in {".png", ".jpg", ".jpeg", ".webp"})
        ):
            raise FileValidationError("Extension incohérente avec le contenu réel du fichier.")
        if mime and (
            (modality == "pdf" and mime != "application/pdf")
            or (modality == "image" and not mime.startswith("image/"))
        ):
            raise FileValidationError("Type MIME incohérent avec le contenu réel du fichier.")
        return ValidatedFile(modality, canonical_mime, digest, len(data))

    if ext in AUDIO_EXTENSIONS or mime.startswith("audio/"):
        if ext:
            try:
                validate_extension(f"audio{ext}")
            except AudioValidationError as error:
                raise FileValidationError(str(error)) from None
        try:
            info = inspect_audio_info(io.BytesIO(data), max_duration_seconds=180.0)
        except AudioValidationError as error:
            raise FileValidationError(str(error)) from None
        return ValidatedFile("audio", info.media_type, digest, len(data))

    if ext == ".txt" or mime == "text/plain":
        if b"\x00" in data:
            raise FileValidationError("Fichier texte binaire invalide.")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise FileValidationError("Encodage UTF-8 requis pour les fichiers texte.") from None
        return ValidatedFile("text", "text/plain", digest, len(data))

    raise FileValidationError("Format de fichier non pris en charge ou signature invalide.")


def tesseract_available() -> bool:
    return shutil.which("tesseract") is not None


def _run_tesseract_ocr(png_bytes: bytes, languages: str = "fra+eng+ara") -> tuple[str, float | None]:
    binary = shutil.which("tesseract")
    if not binary:
        raise FileNotFoundError("tesseract")
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix="sn_ocr_", suffix=".png", delete=False
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(png_bytes)
        proc = subprocess.run(
            [binary, str(tmp_path), "stdout", "-l", languages, "--oem", "1", "--psm", "3"],
            capture_output=True,
            text=True,
            timeout=OCR_TIMEOUT_SECONDS,
            check=False,
        )
        if proc.returncode != 0:
            # Fallback to default English/system lang if fra+eng+ara pack is partially installed.
            proc = subprocess.run(
                [binary, str(tmp_path), "stdout", "--oem", "1", "--psm", "3"],
                capture_output=True,
                text=True,
                timeout=OCR_TIMEOUT_SECONDS,
                check=False,
            )
            if proc.returncode != 0:
                raise RuntimeError("ocr_execution_failed")
        text = proc.stdout.strip()[:MAX_EXTRACTED_CHARS]
        return text, (0.75 if text else 0.0)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def normalize_image_bytes(data: bytes) -> bytes:
    """Validate pixels/dimensions, transpose EXIF orientation, and output clean PNG bytes."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            w, h = img.size
            if w <= 0 or h <= 0 or w > MAX_IMAGE_DIM or h > MAX_IMAGE_DIM or w * h > MAX_IMAGE_PIXELS:
                raise FileValidationError("Dimensions d’image hors limites autorisées.")
            normalized = ImageOps.exif_transpose(img).convert("RGB")
            out = io.BytesIO()
            normalized.save(out, format="PNG")
            return out.getvalue()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as error:
        raise FileValidationError("Image corrompue ou illisible.") from error


def extract_image(
    data: bytes,
    *,
    ocr_fn: OcrCallable | None = None,
    languages: str = "fra+eng+ara",
) -> ExtractionOutcome:
    start = monotonic()
    try:
        clean_png = normalize_image_bytes(data)
    except FileValidationError as error:
        return ExtractionOutcome(
            modality="image",
            state="failed",
            error_code=str(error)[:160],
            latency_ms=int((monotonic() - start) * 1000),
        )

    runner = ocr_fn or _run_tesseract_ocr
    try:
        text, confidence = runner(clean_png, languages)
    except FileNotFoundError:
        return ExtractionOutcome(
            modality="image",
            state="unsupported",
            error_code="ocr_binary_unavailable",
            latency_ms=int((monotonic() - start) * 1000),
            warnings=("Moteur OCR Tesseract non installé sur cet environnement.",),
        )
    except (subprocess.TimeoutExpired, RuntimeError, OSError):
        return ExtractionOutcome(
            modality="image",
            state="failed",
            error_code="ocr_execution_failed",
            latency_ms=int((monotonic() - start) * 1000),
        )

    cleaned = text.strip()[:MAX_EXTRACTED_CHARS]
    if not cleaned:
        return ExtractionOutcome(
            modality="image",
            state="missing",
            confidence=confidence,
            error_code="ocr_no_text_detected",
            latency_ms=int((monotonic() - start) * 1000),
        )
    state: ExtractionState = (
        "partial" if (confidence is not None and confidence < 0.6) else "extracted"
    )
    return ExtractionOutcome(
        modality="image",
        state=state,
        text=cleaned,
        provenance=({"page": 1, "source": "ocr", "chars": len(cleaned)},),
        confidence=confidence,
        page_count=1,
        latency_ms=int((monotonic() - start) * 1000),
    )


def extract_pdf(
    data: bytes,
    *,
    ocr_fn: OcrCallable | None = None,
    languages: str = "fra+eng+ara",
) -> ExtractionOutcome:
    start = monotonic()
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
    except (PdfReadError, ValueError, KeyError, OSError):
        return ExtractionOutcome(
            modality="pdf",
            state="failed",
            error_code="pdf_corrupted",
            latency_ms=int((monotonic() - start) * 1000),
        )

    if reader.is_encrypted:
        return ExtractionOutcome(
            modality="pdf",
            state="unsupported",
            error_code="pdf_password_protected",
            latency_ms=int((monotonic() - start) * 1000),
            warnings=("PDF protégé par mot de passe non pris en charge.",),
        )

    total_pages = len(reader.pages)
    if total_pages == 0:
        return ExtractionOutcome(
            modality="pdf",
            state="missing",
            page_count=0,
            error_code="pdf_empty",
            latency_ms=int((monotonic() - start) * 1000),
        )

    limit_pages = min(total_pages, MAX_PDF_PAGES)
    truncated = total_pages > MAX_PDF_PAGES
    pages_text: list[str] = []
    provenance: list[dict[str, object]] = []
    total_chars = 0

    for idx in range(limit_pages):
        try:
            raw_page = (reader.pages[idx].extract_text() or "").strip()
        except (PdfReadError, ValueError, KeyError, TypeError, OSError):
            raw_page = ""
        if raw_page:
            remaining = MAX_EXTRACTED_CHARS - total_chars
            if remaining <= 0:
                truncated = True
                break
            chunk = raw_page[:remaining]
            pages_text.append(chunk)
            provenance.append({"page": idx + 1, "source": "pdf_text", "chars": len(chunk)})
            total_chars += len(chunk)

    if pages_text:
        return ExtractionOutcome(
            modality="pdf",
            state="partial" if truncated else "extracted",
            text="\n\n".join(pages_text),
            provenance=tuple(provenance),
            confidence=0.95 if not truncated else 0.75,
            page_count=total_pages,
            latency_ms=int((monotonic() - start) * 1000),
            warnings=("PDF tronqué au-delà de 25 pages.",) if truncated else (),
        )

    # Scanned PDF fallback: inspect embedded images on first MAX_OCR_PAGES pages.
    ocr_chunks: list[str] = []
    ocr_prov: list[dict[str, object]] = []
    ocr_confidences: list[float] = []
    ocr_unavailable = False
    for idx in range(min(total_pages, MAX_OCR_PAGES)):
        page = reader.pages[idx]
        try:
            images = list(page.images)
        except (PdfReadError, ValueError, KeyError, TypeError, OSError):
            images = []
        for img_file in images[:2]:
            img_outcome = extract_image(
                img_file.data, ocr_fn=ocr_fn, languages=languages
            )
            if img_outcome.error_code == "ocr_binary_unavailable":
                ocr_unavailable = True
                break
            if img_outcome.text:
                ocr_chunks.append(img_outcome.text)
                ocr_prov.append(
                    {"page": idx + 1, "source": "pdf_ocr", "chars": len(img_outcome.text)}
                )
                if img_outcome.confidence is not None:
                    ocr_confidences.append(img_outcome.confidence)
        if ocr_unavailable:
            break

    if ocr_chunks:
        avg_conf = (
            sum(ocr_confidences) / len(ocr_confidences) if ocr_confidences else None
        )
        return ExtractionOutcome(
            modality="pdf",
            state="partial" if (total_pages > MAX_OCR_PAGES or (avg_conf or 1) < 0.6) else "extracted",
            text="\n\n".join(ocr_chunks)[:MAX_EXTRACTED_CHARS],
            provenance=tuple(ocr_prov),
            confidence=avg_conf,
            page_count=total_pages,
            latency_ms=int((monotonic() - start) * 1000),
        )
    if ocr_unavailable:
        return ExtractionOutcome(
            modality="pdf",
            state="unsupported",
            page_count=total_pages,
            error_code="ocr_binary_unavailable",
            latency_ms=int((monotonic() - start) * 1000),
            warnings=("PDF scanné détecté mais moteur OCR Tesseract indisponible.",),
        )
    return ExtractionOutcome(
        modality="pdf",
        state="missing",
        page_count=total_pages,
        error_code="pdf_no_extractable_text",
        latency_ms=int((monotonic() - start) * 1000),
    )


def extract_audio(
    data: bytes,
    *,
    whisper: WhisperService | None = None,
    settings: Settings | None = None,
    language: str | None = None,
) -> ExtractionOutcome:
    """Transcribe accessible audio using the existing WhisperService and shared heavy-model slot."""
    start = monotonic()
    try:
        info = inspect_audio_info(io.BytesIO(data), max_duration_seconds=180.0)
    except AudioValidationError as error:
        return ExtractionOutcome(
            modality="audio",
            state="failed",
            error_code=str(error)[:160],
            latency_ms=int((monotonic() - start) * 1000),
        )

    service = whisper or WhisperService(settings or Settings.from_env())
    with model_slot() as acquired:
        if not acquired:
            raise TranscriptionBusyError("Un autre traitement IA lourd est déjà en cours.")
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix="sn_audio_", suffix=".bin", delete=False
            ) as handle:
                tmp_path = Path(handle.name)
                handle.write(data)
            result = service.transcribe(
                tmp_path, language=language, duration_seconds=info.duration_seconds
            )
        except TranscriptionUnavailableError:
            return ExtractionOutcome(
                modality="audio",
                state="unsupported",
                duration_seconds=info.duration_seconds,
                error_code="whisper_unavailable",
                latency_ms=int((monotonic() - start) * 1000),
            )
        except (AudioValidationError, ValueError, RuntimeError):
            return ExtractionOutcome(
                modality="audio",
                state="failed",
                duration_seconds=info.duration_seconds,
                error_code="audio_transcription_failed",
                latency_ms=int((monotonic() - start) * 1000),
            )
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)

    text = result.text.strip()[:MAX_EXTRACTED_CHARS]
    prov = tuple(
        {
            "start": round(seg.start, 2),
            "end": round(seg.end, 2),
            "source": "whisper",
            "text": seg.text,
        }
        for seg in (result.segments or [])[:100]
    ) or (
        {"start": 0.0, "end": round(info.duration_seconds, 2), "source": "whisper", "chars": len(text)},
    )
    state: ExtractionState = (
        "missing"
        if not text
        else "partial"
        if result.requires_review
        else "extracted"
    )
    return ExtractionOutcome(
        modality="audio",
        state=state,
        text=text,
        provenance=prov,
        language=result.language,
        confidence=result.language_probability,
        duration_seconds=info.duration_seconds,
        latency_ms=int((monotonic() - start) * 1000),
        warnings=tuple(result.warnings),
    )


def extract_file(
    data: bytes,
    validated: ValidatedFile,
    *,
    ocr_fn: OcrCallable | None = None,
    whisper: WhisperService | None = None,
    settings: Settings | None = None,
) -> ExtractionOutcome:
    if validated.modality == "pdf":
        return extract_pdf(data, ocr_fn=ocr_fn)
    if validated.modality == "image":
        return extract_image(data, ocr_fn=ocr_fn)
    if validated.modality == "audio":
        return extract_audio(data, whisper=whisper, settings=settings)
    start = monotonic()
    text = data.decode("utf-8").strip()[:MAX_EXTRACTED_CHARS]
    return ExtractionOutcome(
        modality="text",
        state="extracted" if text else "missing",
        text=text,
        provenance=({"page": 1, "source": "plain_text", "chars": len(text)},),
        confidence=1.0 if text else 0.0,
        latency_ms=int((monotonic() - start) * 1000),
    )


def _levenshtein(seq_a: list[str], seq_b: list[str]) -> int:
    if not seq_a:
        return len(seq_b)
    if not seq_b:
        return len(seq_a)
    prev = list(range(len(seq_b) + 1))
    for i, a in enumerate(seq_a, 1):
        curr = [i] + [0] * len(seq_b)
        for j, b in enumerate(seq_b, 1):
            cost = 0 if a == b else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr
    return prev[-1]


def compute_cer(reference: str, hypothesis: str) -> float:
    ref = list(" ".join(reference.casefold().split()))
    hyp = list(" ".join(hypothesis.casefold().split()))
    if not ref:
        return 0.0 if not hyp else 1.0
    return round(_levenshtein(ref, hyp) / len(ref), 4)


def compute_wer(reference: str, hypothesis: str) -> float:
    ref = reference.casefold().split()
    hyp = hypothesis.casefold().split()
    if not ref:
        return 0.0 if not hyp else 1.0
    return round(_levenshtein(ref, hyp) / len(ref), 4)


def current_rss_mb() -> float:
    """Measure current process RSS in MiB without external dependencies."""
    if os.name == "nt":
        import ctypes

        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_ulong),
                ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = PROCESS_MEMORY_COUNTERS()
        counters.cb = ctypes.sizeof(counters)
        get_proc = ctypes.windll.kernel32.GetCurrentProcess
        get_proc.restype = ctypes.c_void_p
        get_mem = ctypes.windll.psapi.GetProcessMemoryInfo
        get_mem.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
        get_mem.restype = ctypes.c_int
        if get_mem(get_proc(), ctypes.byref(counters), counters.cb):
            return round(counters.WorkingSetSize / (1024 * 1024), 2)
    return 0.0
