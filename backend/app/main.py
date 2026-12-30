"""API de démonstration locale de transcription de notes vocales.

Ne pas exposer sur Internet en l'état. Utiliser uniquement 127.0.0.1.
"""

import hmac
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from time import perf_counter
from typing import Annotated, Literal

from cryptography.fernet import InvalidToken
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    UploadFile,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.audio_validation import AudioValidationError, inspect_audio, validate_extension
from app.config import Settings
from app.db import HistoryDatabase
from app.history import Conflict, NotFound
from app.history_api import router as history_router
from app.history_auth import AuthenticationError, RateLimitExceeded, consume_rate
from app.ml_api import METRICS, metrics_router, ml_router
from app.request_limits import ApiRequestLimits
from app.schemas import TranscriptionResult
from app.security_hardening import enforce_production_guard
from app.transcription import (
    TranscriptionBusyError,
    TranscriptionUnavailableError,
    WhisperService,
)
from app.whatsapp import WhatsAppSettings
from app.whatsapp_api import router as whatsapp_router

CHUNK_BYTES = 1024 * 1024


def create_app(
    *,
    settings: Settings | None = None,
    service: WhisperService | None = None,
    inspector: Callable[..., float] = inspect_audio,
    history_database: HistoryDatabase | None = None,
    whatsapp_settings: WhatsAppSettings | None = None,
    inbound_webhooks: bool = True,
    demo_mode: bool = False,
) -> FastAPI:
    enforce_production_guard(demo=demo_mode)
    settings = settings or Settings.from_env()
    service = service or WhisperService(settings)
    history_database = history_database or HistoryDatabase.from_env()
    is_prod = os.getenv("SMARTNOTIFY_ENV", "").strip().lower() == "production"
    app = FastAPI(
        title="SmartNotify AI",
        description="API locale pour la transcription et l’historique SmartNotify.",
        version="0.2.0",
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
    )
    app.state.history_database = history_database
    app.state.api_key = settings.api_key
    app.state.whatsapp = (
        (whatsapp_settings or WhatsAppSettings.from_env()) if inbound_webhooks else None
    )
    cors_origins = [
        origin.strip()
        for origin in os.getenv("SMARTNOTIFY_CORS_ORIGINS", "").split(",")
        if origin.strip() and origin.strip() != "*"
    ]
    if cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "X-API-Key"],
        )
    app.add_middleware(ApiRequestLimits, max_audio_bytes=settings.max_upload_bytes)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        started = perf_counter()
        response = await call_next(request)
        METRICS.observe_http(
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            duration_s=perf_counter() - started,
        )
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    app.include_router(history_router)
    app.include_router(whatsapp_router)
    app.include_router(ml_router)
    app.include_router(metrics_router)

    def local_page(filename: str):
        return FileResponse(
            Path(__file__).with_name(filename),
            media_type="text/html",
            headers={
                "Cache-Control": "no-store",
                "Content-Security-Policy": (
                    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
                ),
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/brouillons", include_in_schema=False)
    def gmail_draft_review():
        return local_page("draft_review.html")

    @app.get("/rappels", include_in_schema=False)
    def gmail_reminder_page():
        return local_page("reminder_review.html")

    @app.exception_handler(AuthenticationError)
    async def authentication_failed(_request, _error):
        return JSONResponse(
            {"detail": "Identifiants ou session invalides."},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )

    @app.exception_handler(NotFound)
    async def resource_missing(_request, _error):
        return JSONResponse({"detail": "Ressource introuvable."}, status_code=404)

    @app.exception_handler(Conflict)
    async def resource_conflict(_request, error):
        return JSONResponse({"detail": str(error)}, status_code=409)

    @app.exception_handler(RateLimitExceeded)
    async def rate_exceeded(_request, error):
        return JSONResponse(
            {"detail": "Trop de requêtes. Réessaie plus tard."},
            status_code=429,
            headers={"Retry-After": str(error.retry_after)},
        )

    @app.exception_handler(InvalidToken)
    @app.exception_handler(SQLAlchemyError)
    async def storage_unavailable(_request, _error):
        return JSONResponse(
            {"detail": "Historique temporairement indisponible."}, status_code=503
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, error):
        details = [
            {"loc": item["loc"], "type": item["type"], "msg": item["msg"]}
            for item in error.errors()
        ]
        return JSONResponse({"detail": details}, status_code=422)

    def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
        if not settings.api_key:
            raise HTTPException(
                status_code=503,
                detail="Configurer SMARTNOTIFY_API_KEY pour activer cette route.",
            )
        if not x_api_key or not hmac.compare_digest(
            x_api_key.encode(), settings.api_key.encode()
        ):
            raise HTTPException(
                status_code=401, detail="Clé API absente ou incorrecte."
            )
        if history_database is not None:
            consume_rate(
                history_database,
                f"transcription:{settings.api_key}",
                limit=10,
                period=60,
            )

    @app.get("/api/v1/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "module": "whisper-mvp", "mode": "local-only"}

    @app.post(
        "/api/v1/transcriptions",
        response_model=TranscriptionResult,
        dependencies=[Depends(require_api_key)],
    )
    async def transcribe_audio(
        file: Annotated[UploadFile, File()],
        language: Annotated[Literal["auto", "fr", "en", "ar"], Form()] = "auto",
    ) -> TranscriptionResult:
        try:
            extension = validate_extension(file.filename)
        except AudioValidationError as exc:
            raise HTTPException(status_code=415, detail=str(exc)) from exc

        temporary_path: Path | None = None
        try:
            # Ne jamais utiliser le nom de fichier transmis dans un chemin local.
            with tempfile.NamedTemporaryFile(
                prefix="smartnotify_audio_", suffix=extension, delete=False
            ) as temp:
                temporary_path = Path(temp.name)
                size = 0
                while True:
                    chunk = await file.read(CHUNK_BYTES)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > settings.max_upload_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail="Fichier audio trop volumineux (max. 10 Mo).",
                        )
                    temp.write(chunk)
            if size == 0:
                raise HTTPException(status_code=400, detail="Fichier vide.")

            try:
                duration = await run_in_threadpool(
                    inspector,
                    temporary_path,
                    max_duration_seconds=settings.max_audio_seconds,
                )
            except AudioValidationError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            except RuntimeError as exc:
                raise HTTPException(
                    status_code=503, detail="Module de validation audio indisponible."
                ) from exc

            try:
                return await run_in_threadpool(
                    service.transcribe,
                    temporary_path,
                    language=None if language == "auto" else language,
                    duration_seconds=duration,
                )
            except TranscriptionBusyError as exc:
                raise HTTPException(status_code=429, detail=str(exc)) from exc
            except TranscriptionUnavailableError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
        finally:
            await file.close()
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    return app


app = create_app()
