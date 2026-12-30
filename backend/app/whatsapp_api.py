"""Signature-checked WhatsApp Business callback, inactive without configuration."""

import json
import re
from hmac import compare_digest

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse
from sqlalchemy.exc import SQLAlchemyError

from app.db import HistoryDatabase
from app.request_limits import ApiRequestLimits
from app.whatsapp import (
    WhatsAppError,
    WhatsAppSettings,
    import_business_messages,
    valid_signature,
)

router = APIRouter(prefix="/api/v1/webhooks/whatsapp", tags=["WhatsApp Business"])


def create_webhook_app(database: HistoryDatabase, config: WhatsAppSettings) -> FastAPI:
    app = FastAPI(
        docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False
    )
    app.state.history_database = database
    app.state.whatsapp = config
    app.add_middleware(ApiRequestLimits, max_audio_bytes=0)
    app.include_router(router)
    return app


def configured(request: Request):
    config = request.app.state.whatsapp
    if config is None or request.app.state.history_database is None:
        raise HTTPException(404, "Webhook indisponible.")
    return config


@router.get("")
def verify_wa_webhook(request: Request) -> PlainTextResponse:
    config = configured(request)
    params = request.query_params
    challenge = params.get("hub.challenge", "")
    token = params.get("hub.verify_token", "")
    if (
        params.get("hub.mode") != "subscribe"
        or len(token) > 256
        or not compare_digest(token.encode(), config.verify_token.encode())
        or not re.fullmatch(r"[0-9]{1,80}", challenge)
    ):
        raise HTTPException(403, "Vérification refusée.")
    return PlainTextResponse(challenge)


@router.post("")
async def receive_wa_webhook(request: Request) -> PlainTextResponse:
    config = configured(request)
    raw = await request.body()
    signature = request.headers.get("x-hub-signature-256", "")
    if not valid_signature(raw, signature, config.app_secret):
        raise HTTPException(403, "Signature invalide.")
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):
        raise HTTPException(400, "Notification illisible.") from None
    try:
        await run_in_threadpool(
            import_business_messages,
            request.app.state.history_database,
            config,
            payload,
        )
    except WhatsAppError as error:
        raise HTTPException(error.status, str(error)) from None
    except (InvalidToken, SQLAlchemyError):
        raise HTTPException(503, "Historique temporairement indisponible.") from None
    return PlainTextResponse("OK")
