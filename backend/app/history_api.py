"""Versioned and authenticated endpoints for the SmartNotify workspace."""

from dataclasses import replace
from typing import Annotated

import httpx
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.assistant_service import (
    cancel_task_reminder,
    complete_task,
    create_channel_draft,
    create_manual_task,
    enqueue_draft_job,
    export_confirmed_ics,
    list_all_drafts,
    list_unified_tasks,
    regenerate_draft,
    reschedule_or_confirm_task,
)
from app.audio_validation import AUDIO_EXTENSIONS
from app.classification import KeywordRule
from app.classification_worker import process_history
from app.connectors import (
    SourceStatus,
    get_source_status,
    list_source_statuses,
    revoke_source,
    set_source_paused,
)
from app.db import HistoryDatabase
from app.extraction_worker import ingest_voluntary_share, list_message_extractions
from app.gmail import GmailClient, GmailResponseTooLarge
from app.gmail_delivery import GmailDelivery
from app.gmail_history import GmailStore
from app.gmail_mobile_reminders import mobile_enabled, set_mobile_delivery
from app.gmail_oauth import (
    GmailAuthRequired,
    GmailError,
    complete_gmail_web_oauth,
    start_gmail_web_oauth,
    web_oauth_client_from_env,
)
from app.gmail_reminder_sync import (
    get_authority,
    get_reminder_offsets,
    set_reminder_offsets,
)
from app.gmail_reminders import change_reminder
from app.gmail_reminders import list_reminders as list_gmail_reminders
from app.history import HistoryRepository
from app.history_auth import (
    SESSION_LIFETIME_SECONDS,
    AuthenticationError,
    authorize,
    consume_rate,
    login,
    revoke,
)
from app.history_schemas import (
    ChannelDraftSummary,
    ConnectorCapabilitiesView,
    ConnectorStatusView,
    ContentState,
    DraftApproval,
    DraftDelivery,
    DraftGenerateRequest,
    DraftSend,
    DraftSummary,
    DraftUpdate,
    DraftView,
    ExtractionView,
    FeedbackCreate,
    FeedbackView,
    GmailMobileReminders,
    GmailReminderAuthorityView,
    GmailReminderDate,
    GmailReminderOffsetsView,
    GmailReminderView,
    GmailWebOAuthCallbackRequest,
    GmailWebOAuthStartRequest,
    GmailWebOAuthStartView,
    KeywordRuleSchema,
    Login,
    ManualTaskCreate,
    MessageCreate,
    MessageDetail,
    MessageKind,
    MessageStateUpdate,
    MessageView,
    MfaCodeInput,
    Page,
    Priority,
    PriorityUpdate,
    PurgeRequestInput,
    PushSubscriptionCreate,
    RecordId,
    ReminderState,
    ReminderView,
    RetentionPolicyInput,
    SessionInfo,
    SourceKind,
    SourceView,
    TaskState,
    TaskView,
    UnifiedTaskView,
    UserPreferencesSchema,
    VipCompanyCreate,
    VipCompanyView,
    VipContactCreate,
    VipContactView,
)
from app.models import ConnectedSource, Message, ReminderSyncOutbox
from app.observability import technical_metrics
from app.personalization import (
    UserPreferencesData,
    add_vip_company,
    add_vip_contact,
    delete_vip_company,
    delete_vip_contact,
    get_model_insights,
    get_user_preferences,
    list_vip_companies,
    list_vip_contacts,
    reclassify_uncorrected,
    rollback_user_model,
    train_user_model,
    update_user_preferences,
)
from app.reminder_dates import ReminderOffsets
from app.security_hardening import (
    activate_totp,
    disable_totp,
    enforce_retention,
    enroll_totp,
    export_owner_data,
    get_retention_policy,
    purge_owner_data,
    set_retention_policy,
)
from app.web_push import (
    delete_subscription,
    list_subscriptions,
    register_subscription,
    send_test_push,
)
from app.whatsapp import WhatsAppError, business_media_id, fetch_business_media

router = APIRouter(prefix="/api/v1")
bearer_scheme = HTTPBearer(auto_error=False)


def get_database(request: Request) -> HistoryDatabase:
    database = request.app.state.history_database
    if database is None:
        raise HTTPException(
            503,
            "Historique indisponible. Configure la base locale ou lance le mode démo.",
        )
    return database


def bearer_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> str:
    if credentials is None:
        raise AuthenticationError
    return credentials.credentials


Database = Annotated[HistoryDatabase, Depends(get_database)]
Token = Annotated[str, Depends(bearer_token)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=100_000)]


def repository(token: Token, database: Database) -> HistoryRepository:
    return HistoryRepository(database, authorize(database, token).user_id)


Repository = Annotated[HistoryRepository, Depends(repository)]


@router.post("/auth/login", tags=["Sessions"])
def login_route(body: Login, request: Request, database: Database) -> SessionInfo:
    client = request.client.host if request.client else "local"
    return SessionInfo(
        access_token=login(
            database,
            body.username,
            body.password,
            client,
            totp_code=body.totp_code,
        ),
        expires_in=SESSION_LIFETIME_SECONDS,
    )


@router.post("/auth/rotate", tags=["Sessions"])
def rotate_route(token: Token, database: Database) -> SessionInfo:
    replacement = revoke(database, token, rotate=True)
    return SessionInfo(access_token=replacement, expires_in=SESSION_LIFETIME_SECONDS)


@router.post("/auth/logout", tags=["Sessions"], status_code=204)
def logout_route(token: Token, database: Database) -> Response:
    revoke(database, token)
    return Response(status_code=204)


@router.get("/dashboard/summary", tags=["Historique"])
def dashboard_summary(repo: Repository) -> dict:
    """Global owner-scoped KPI counters (never computed from a single paginated page)."""
    from sqlalchemy import func, select

    from app.models import DraftResponse, Reminder, Task, utcnow

    now = utcnow()
    with repo.db.sessions() as session:
        prio_rows = session.execute(
            select(Message.priority, func.count(Message.id))
            .where(Message.user_id == repo.user_id)
            .group_by(Message.priority)
        ).all()
        counts = {prio: int(cnt) for prio, cnt in prio_rows}
        open_tasks = int(
            session.scalar(
                select(func.count(Task.id)).where(
                    Task.user_id == repo.user_id, Task.state == "open"
                )
            )
            or 0
        )
        due_reminders = int(
            session.scalar(
                select(func.count(Reminder.id)).where(
                    Reminder.user_id == repo.user_id,
                    Reminder.state == "scheduled",
                    Reminder.fire_at <= now,
                )
            )
            or 0
        )
        pending_drafts = int(
            session.scalar(
                select(func.count(DraftResponse.id)).where(
                    DraftResponse.user_id == repo.user_id,
                    DraftResponse.state.in_(("generated", "edited", "saved", "approved")),
                )
            )
            or 0
        )
        sources_count = int(
            session.scalar(
                select(func.count(ConnectedSource.id)).where(
                    ConnectedSource.user_id == repo.user_id
                )
            )
            or 0
        )
        unread_messages = int(
            session.scalar(
                select(func.count(Message.id)).where(
                    Message.user_id == repo.user_id, Message.read_at.is_(None)
                )
            )
            or 0
        )
        unhandled_messages = int(
            session.scalar(
                select(func.count(Message.id)).where(
                    Message.user_id == repo.user_id, Message.handled_at.is_(None)
                )
            )
            or 0
        )
    return {
        "counts": {
            "P1": counts.get("P1", 0),
            "P2": counts.get("P2", 0),
            "P3": counts.get("P3", 0),
            "review": counts.get("review", 0),
        },
        "total_messages": sum(counts.values()),
        "unread_messages": unread_messages,
        "unhandled_messages": unhandled_messages,
        "open_tasks": open_tasks,
        "due_reminders": due_reminders,
        "pending_drafts": pending_drafts,
        "sources_count": sources_count,
    }


@router.get("/messages/search", tags=["Historique"])
def search_messages(
    repo: Repository,
    q: Annotated[str, Query(min_length=1, max_length=120)],
    limit: Limit = 20,
    offset: Offset = 0,
    source_id: RecordId | None = None,
    priority: Priority | None = None,
    kind: MessageKind | None = None,
    content_state: ContentState | None = None,
    unread: bool | None = None,
    handled: bool | None = None,
    has_due: bool | None = None,
) -> Page[MessageView]:
    """Combined owner-scoped search + filters applied before pagination (max 500 candidates)."""
    return repo.messages(
        limit=limit,
        offset=offset,
        source_id=source_id,
        priority=priority,
        kind=kind,
        content_state=content_state,
        unread=unread,
        handled=handled,
        has_due=has_due,
        q=q,
    )


@router.get("/messages", tags=["Historique"])
def list_messages(
    repo: Repository,
    limit: Limit = 20,
    offset: Offset = 0,
    source_id: RecordId | None = None,
    priority: Priority | None = None,
    kind: MessageKind | None = None,
    content_state: ContentState | None = None,
    unread: bool | None = None,
    handled: bool | None = None,
    has_due: bool | None = None,
    q: Annotated[str | None, Query(min_length=1, max_length=120)] = None,
) -> Page[MessageView]:
    return repo.messages(
        limit=limit,
        offset=offset,
        source_id=source_id,
        priority=priority,
        kind=kind,
        content_state=content_state,
        unread=unread,
        handled=handled,
        has_due=has_due,
        q=q,
    )


@router.patch("/messages/{message_id}/state", tags=["Historique"])
def edit_message_state(
    message_id: RecordId, body: MessageStateUpdate, repo: Repository
) -> MessageView:
    return repo.set_message_state(
        message_id, is_read=body.is_read, is_handled=body.is_handled
    )


@router.post(
    "/messages",
    tags=["Historique"],
    status_code=201,
    responses={200: {"description": "Message déjà enregistré"}},
)
def create_message(
    body: MessageCreate, repo: Repository, response: Response
) -> MessageView:
    message, created = repo.add_message(body)
    if not created:
        response.status_code = 200
    return message


@router.get("/messages/{message_id}", tags=["Historique"])
def get_message(message_id: RecordId, repo: Repository) -> MessageDetail:
    detail = repo.message(message_id)
    detail.extractions = list_message_extractions(repo, message_id)
    return detail


@router.get("/messages/{message_id}/extractions", tags=["Historique"])
def get_message_extractions(
    message_id: RecordId, repo: Repository
) -> list[ExtractionView]:
    return list_message_extractions(repo, message_id)


@router.post("/ingest/share", tags=["Import volontaire"], status_code=201)
async def ingest_share(
    repo: Repository,
    text: Annotated[str | None, Form()] = None,
    subject: Annotated[str | None, Form()] = None,
    remote_id: Annotated[str | None, Form()] = None,
    file: Annotated[UploadFile | None, File()] = None,
) -> MessageDetail:
    consume_rate(repo.db, f"ingest-share:{repo.user_id}", limit=20, period=60)
    file_bytes: bytes | None = None
    filename: str | None = None
    declared_mime: str | None = None
    if file is not None:
        filename = file.filename
        declared_mime = file.content_type
        chunks = bytearray()
        max_bytes = 10 * 1024 * 1024
        while chunk := await file.read(1024 * 1024):
            if len(chunks) + len(chunk) > max_bytes:
                raise HTTPException(413, "Fichier trop volumineux (limite de 10 Mio).")
            chunks.extend(chunk)
        file_bytes = bytes(chunks)
    msg_id = ingest_voluntary_share(
        repo,
        text=text,
        subject=subject,
        filename=filename,
        file_bytes=file_bytes,
        declared_mime=declared_mime,
        remote_id=remote_id,
    )
    detail = repo.message(msg_id)
    detail.extractions = list_message_extractions(repo, msg_id)
    return detail


@router.get(
    "/messages/{message_id}/audio",
    tags=["Historique"],
    response_class=Response,
    responses={
        200: {
            "description": "Vocal original",
            "content": {
                media: {"schema": {"type": "string", "format": "binary"}}
                for media in (*AUDIO_EXTENSIONS, "application/octet-stream")
            },
        }
    },
)
def download_audio(message_id: RecordId, repo: Repository) -> Response:
    consume_rate(repo.db, f"voice-download:{repo.user_id}", limit=30, period=60)
    data, media_type = repo.voice_audio(message_id)
    extension = AUDIO_EXTENSIONS.get(media_type)
    return Response(
        data,
        media_type=media_type if extension else "application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="vocal-telegram.{extension or "bin"}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/messages/{message_id}/attachments/{attachment_id}/download",
    tags=["Historique"],
    response_class=Response,
    responses={
        200: {
            "content": {
                "application/octet-stream": {
                    "schema": {"type": "string", "format": "binary"}
                }
            }
        }
    },
)
def download_remote_attachment(
    message_id: RecordId, attachment_id: RecordId, repo: Repository, request: Request
) -> Response:
    consume_rate(repo.db, f"remote-attachment:{repo.user_id}", limit=10, period=60)
    with repo.db.sessions() as session:
        source_id = repo.get(session, Message, message_id).source_id
        kind = repo.get(session, ConnectedSource, source_id).kind
    if kind == "whatsapp_business":
        config = request.app.state.whatsapp
        if config is None:
            raise HTTPException(
                409, "Configure WhatsApp Business pour retrouver ce média."
            )
        media_id = business_media_id(repo, config, message_id, attachment_id)
        try:
            with httpx.Client(
                timeout=httpx.Timeout(35, connect=10),
                trust_env=False,
                follow_redirects=False,
            ) as http:
                data = fetch_business_media(http, config, media_id)
        except WhatsAppError as error:
            raise HTTPException(error.status, str(error)) from None
    else:
        data = gmail_attachment(repo, source_id, message_id, attachment_id)
    with repo.db.sessions.begin() as session:
        repo.audit(session, "source.attachment_downloaded", attachment_id)
    return Response(
        data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": 'attachment; filename="piece-jointe-smartnotify.bin"',
            "X-Content-Type-Options": "nosniff",
        },
    )


def gmail_attachment(
    repo: HistoryRepository, source_id: str, message_id: str, attachment_id: str
) -> bytes:
    store = GmailStore(repo.db, repo.user_id, source_id)
    account, snapshot, remote_message, remote_part, size = store.download_context(
        message_id, attachment_id
    )
    try:
        with httpx.Client(
            timeout=httpx.Timeout(35, connect=10),
            trust_env=False,
            follow_redirects=False,
        ) as http:
            client = GmailClient(
                http,
                account.config,
                account.tokens,
                on_refresh=lambda tokens: store.replace_download_credentials(
                    snapshot, replace(account, tokens=tokens)
                ),
            )
            data = client.attachment(remote_message, remote_part, size)
    except GmailAuthRequired:
        raise HTTPException(
            409, "Reconnecte Gmail pour récupérer cette pièce jointe."
        ) from None
    except GmailResponseTooLarge:
        raise HTTPException(413, "Pièce jointe Gmail trop volumineuse.") from None
    except GmailError as error:
        status = error.status if error.status in {404, 429} else 502
        raise HTTPException(status, "La pièce jointe Gmail est indisponible.") from None
    return data


@router.patch("/messages/{message_id}/priority", tags=["Historique"])
def edit_priority(
    message_id: RecordId, body: PriorityUpdate, repo: Repository
) -> MessageView:
    return repo.set_priority(
        message_id,
        body.priority,
        note=body.note,
        allow_training=body.allow_training,
    )


def _connector_status_view(item: SourceStatus) -> ConnectorStatusView:
    cap = item.capabilities
    return ConnectorStatusView(
        id=item.id,
        kind=item.kind,
        label=item.label,
        enabled=item.enabled,
        status=item.status,
        last_sync_at=item.last_sync_at,
        lag_seconds=item.lag_seconds,
        last_error=item.last_error,
        pending_jobs=item.pending_jobs,
        failed_jobs=item.failed_jobs,
        message_count=item.message_count,
        capabilities=ConnectorCapabilitiesView(
            source_kind=cap.source_kind,
            collects=list(cap.collects),
            can_sync=cap.can_sync,
            can_receive_media=cap.can_receive_media,
            can_send_confirmed=cap.can_send_confirmed,
            send_mode=cap.send_mode,
            scopes=list(cap.scopes),
            limits=cap.limits,
        ),
    )


@router.get("/sources", tags=["Historique"])
def list_sources(
    repo: Repository, limit: Limit = 20, offset: Offset = 0
) -> Page[SourceView]:
    return repo.sources(limit=limit, offset=offset)


@router.get("/sources/status", tags=["Connecteurs"])
def list_connector_statuses(repo: Repository) -> list[ConnectorStatusView]:
    return [_connector_status_view(item) for item in list_source_statuses(repo)]


@router.get("/sources/{source_id}/status", tags=["Connecteurs"])
def get_connector_status(source_id: RecordId, repo: Repository) -> ConnectorStatusView:
    return _connector_status_view(get_source_status(repo, source_id))


@router.post("/sources/{source_id}/pause", tags=["Connecteurs"])
def pause_connector(source_id: RecordId, repo: Repository) -> ConnectorStatusView:
    consume_rate(repo.db, f"source-control:{repo.user_id}", limit=20, period=60)
    return _connector_status_view(set_source_paused(repo, source_id, paused=True))


@router.post("/sources/{source_id}/resume", tags=["Connecteurs"])
def resume_connector(source_id: RecordId, repo: Repository) -> ConnectorStatusView:
    consume_rate(repo.db, f"source-control:{repo.user_id}", limit=20, period=60)
    return _connector_status_view(set_source_paused(repo, source_id, paused=False))


@router.post("/sources/{source_id}/revoke", tags=["Connecteurs"])
def revoke_connector(source_id: RecordId, repo: Repository) -> ConnectorStatusView:
    consume_rate(repo.db, f"source-control:{repo.user_id}", limit=10, period=60)
    return _connector_status_view(revoke_source(repo, source_id))


def _require_web_oauth(request: Request):
    client = getattr(request.app.state, "gmail_web_oauth", None) or web_oauth_client_from_env()
    if client is None:
        raise HTTPException(
            503,
            "OAuth web Google non configuré (SMARTNOTIFY_GMAIL_WEB_CLIENT_ID/SECRET/REDIRECT_URI).",
        )
    return client


@router.post("/sources/gmail/connect", tags=["Connecteurs"])
def gmail_web_connect(
    body: GmailWebOAuthStartRequest, repo: Repository, request: Request
) -> GmailWebOAuthStartView:
    consume_rate(repo.db, f"gmail-oauth:{repo.user_id}", limit=10, period=60)
    client = _require_web_oauth(request)
    auth = start_gmail_web_oauth(
        repo, client, purpose=body.purpose, login_hint=body.login_hint
    )
    return GmailWebOAuthStartView(
        authorize_url=auth.authorize_url,
        state=auth.state,
        expires_at=auth.expires_at,
        scopes=list(auth.scopes),
    )


@router.post("/sources/gmail/callback", tags=["Connecteurs"])
def gmail_web_callback(
    body: GmailWebOAuthCallbackRequest, repo: Repository, request: Request
) -> dict:
    consume_rate(repo.db, f"gmail-oauth:{repo.user_id}", limit=10, period=60)
    client = _require_web_oauth(request)
    http_override = getattr(request.app.state, "gmail_web_oauth_http", None)
    try:
        if http_override is not None:
            return complete_gmail_web_oauth(
                repo,
                client,
                http_override,
                callback_url=body.callback_url,
                state=body.state,
            )
        with httpx.Client(
            timeout=httpx.Timeout(30, connect=10),
            trust_env=False,
            follow_redirects=False,
        ) as http:
            return complete_gmail_web_oauth(
                repo,
                client,
                http,
                callback_url=body.callback_url,
                state=body.state,
            )
    except GmailAuthRequired as error:
        raise HTTPException(409, str(error)) from None
    except GmailError as error:
        raise HTTPException(502, str(error)) from None


@router.get("/tasks", tags=["Historique"])
def list_tasks(
    repo: Repository,
    limit: Limit = 20,
    offset: Offset = 0,
    state: TaskState | None = None,
) -> Page[TaskView]:
    return repo.tasks(limit=limit, offset=offset, state=state)


@router.get("/tasks/unified", tags=["Tâches & Rappels"])
def list_all_tasks_unified(
    repo: Repository,
    limit: Limit = 50,
    offset: Offset = 0,
    state: TaskState | None = None,
    source_kind: SourceKind | None = None,
) -> Page[UnifiedTaskView]:
    return list_unified_tasks(
        repo, limit=limit, offset=offset, state=state, source_kind=source_kind
    )


@router.patch("/tasks/{task_id}/due", tags=["Tâches & Rappels"])
def reschedule_task(
    task_id: RecordId, body: GmailReminderDate, repo: Repository
) -> UnifiedTaskView:
    return reschedule_or_confirm_task(
        repo, task_id, body.local_due_at, expected_version=body.expected_version
    )


@router.post("/tasks/{task_id}/complete", tags=["Tâches & Rappels"])
def complete_task_route(task_id: RecordId, repo: Repository) -> UnifiedTaskView:
    return complete_task(repo, task_id)


@router.post("/tasks/{task_id}/cancel-reminder", tags=["Tâches & Rappels"])
def cancel_task_reminder_route(task_id: RecordId, repo: Repository) -> UnifiedTaskView:
    return cancel_task_reminder(repo, task_id)


@router.get("/reminders", tags=["Historique"])
def list_reminders(
    repo: Repository,
    limit: Limit = 20,
    offset: Offset = 0,
    state: ReminderState | None = None,
) -> Page[ReminderView]:
    return repo.reminders(limit=limit, offset=offset, state=state)


@router.get("/gmail-reminders", tags=["Rappels Gmail"])
def detected_gmail_reminders(
    repo: Repository, limit: Limit = 20, offset: Offset = 0
) -> Page[GmailReminderView]:
    return list_gmail_reminders(repo, limit, offset)


@router.get("/gmail-reminders/mobile", tags=["Rappels Gmail"])
def gmail_mobile_preferences(repo: Repository) -> GmailMobileReminders:
    return GmailMobileReminders(enabled=mobile_enabled(repo.db, repo.user_id))


@router.patch("/gmail-reminders/mobile", tags=["Rappels Gmail"])
def update_gmail_mobile_preferences(
    body: GmailMobileReminders, repo: Repository
) -> GmailMobileReminders:
    set_mobile_delivery(repo.db, repo.user_id, body.enabled)
    return body


@router.get("/gmail-reminders/authority", tags=["Rappels Gmail"])
def gmail_reminder_authority(repo: Repository) -> GmailReminderAuthorityView:
    auth = get_authority(repo.db, repo.user_id)
    with repo.db.sessions() as session:
        from sqlalchemy import func, select

        pending = session.scalar(
            select(func.count())
            .select_from(ReminderSyncOutbox)
            .where(
                ReminderSyncOutbox.user_id == repo.user_id,
                ReminderSyncOutbox.state.in_(("pending", "in_flight", "unknown")),
            )
        )
    return GmailReminderAuthorityView(
        authority=auth.authority,
        source_id=auth.source_id,
        sync_channel_ready=auth.sync_channel_ready,
        reason=auth.reason,
        updated_at=auth.updated_at,
        mobile_enabled=mobile_enabled(repo.db, repo.user_id),
        pending_outbox=int(pending or 0),
    )


@router.get("/gmail-reminders/offsets", tags=["Rappels Gmail"])
def gmail_reminder_offsets(repo: Repository) -> GmailReminderOffsetsView:
    offsets = get_reminder_offsets(repo.db, repo.user_id)
    return GmailReminderOffsetsView(
        meeting_minutes=offsets.meeting_minutes,
        deadline_hours=offsets.deadline_hours,
        date_only_hour=offsets.date_only_hour,
        date_only_minute=offsets.date_only_minute,
    )


@router.patch("/gmail-reminders/offsets", tags=["Rappels Gmail"])
def update_gmail_reminder_offsets(
    body: GmailReminderOffsetsView, repo: Repository
) -> GmailReminderOffsetsView:
    saved = set_reminder_offsets(
        repo.db,
        repo.user_id,
        ReminderOffsets(
            meeting_minutes=body.meeting_minutes,
            deadline_hours=body.deadline_hours,
            date_only_hour=body.date_only_hour,
            date_only_minute=body.date_only_minute,
        ),
    )
    return GmailReminderOffsetsView(
        meeting_minutes=saved.meeting_minutes,
        deadline_hours=saved.deadline_hours,
        date_only_hour=saved.date_only_hour,
        date_only_minute=saved.date_only_minute,
    )


@router.patch("/gmail-reminders/{task_id}", tags=["Rappels Gmail"])
def schedule_gmail_reminder(
    task_id: RecordId, body: GmailReminderDate, repo: Repository
) -> GmailReminderView:
    return change_reminder(
        repo,
        task_id,
        "scheduled",
        body.local_due_at,
        expected_version=body.expected_version,
    )


@router.post("/gmail-reminders/{task_id}/cancel", tags=["Rappels Gmail"])
def cancel_gmail_reminder(task_id: RecordId, repo: Repository) -> GmailReminderView:
    return change_reminder(repo, task_id, "cancel")


@router.post("/gmail-reminders/{task_id}/dismiss", tags=["Rappels Gmail"])
def dismiss_gmail_reminder(task_id: RecordId, repo: Repository) -> GmailReminderView:
    return change_reminder(repo, task_id, "dismiss")


@router.get("/drafts", tags=["Historique"])
def list_gmail_drafts(
    repo: Repository, limit: Limit = 20, offset: Offset = 0
) -> Page[DraftSummary]:
    return repo.gmail_drafts(limit=limit, offset=offset)


@router.get("/drafts/all", tags=["Brouillons"])
def list_multichannel_drafts(
    repo: Repository, limit: Limit = 20, offset: Offset = 0
) -> list[ChannelDraftSummary]:
    return [
        ChannelDraftSummary(**item)
        for item in list_all_drafts(repo, limit=limit, offset=offset)
    ]


@router.post("/messages/{message_id}/drafts", tags=["Brouillons"], status_code=201)
def generate_message_draft(
    message_id: RecordId,
    repo: Repository,
    body: DraftGenerateRequest | None = None,
) -> DraftView:
    consume_rate(repo.db, f"draft-gen:{repo.user_id}", limit=10, period=60)
    req = body or DraftGenerateRequest()
    with httpx.Client(timeout=httpx.Timeout(60, connect=5), trust_env=False) as http:
        draft = create_channel_draft(
            repo, message_id, http, tone=req.tone, language=req.language
        )
    return repo.draft(draft.id)


@router.post(
    "/messages/{message_id}/drafts/async", tags=["Brouillons"], status_code=202
)
def enqueue_message_draft(message_id: RecordId, repo: Repository) -> dict:
    consume_rate(repo.db, f"draft-gen:{repo.user_id}", limit=10, period=60)
    return enqueue_draft_job(repo, message_id)


@router.get("/jobs/{job_id}", tags=["Observabilité"])
def get_job_status(job_id: RecordId, repo: Repository) -> dict:
    from app.models import ProcessingJob

    with repo.db.sessions() as session:
        job = repo.get(session, ProcessingJob, job_id)
        return {
            "id": job.id,
            "kind": job.kind,
            "state": job.state,
            "attempts": job.attempts,
            "message_id": job.message_id,
        }


@router.post("/drafts/{draft_id}/regenerate", tags=["Brouillons"])
def regenerate_message_draft(
    draft_id: RecordId,
    repo: Repository,
    body: DraftGenerateRequest | None = None,
) -> DraftView:
    consume_rate(repo.db, f"draft-gen:{repo.user_id}", limit=10, period=60)
    req = body or DraftGenerateRequest()
    with httpx.Client(timeout=httpx.Timeout(60, connect=5), trust_env=False) as http:
        draft = regenerate_draft(
            repo, draft_id, http, tone=req.tone, language=req.language
        )
    return repo.draft(draft.id)


@router.post("/tasks", tags=["Historique"], status_code=201)
def create_task(body: ManualTaskCreate, repo: Repository) -> dict:
    return create_manual_task(
        repo,
        title=body.title,
        local_due_at=body.local_due_at,
        message_id=body.message_id,
        kind=body.kind,
    )


@router.get("/reminders/export.ics", tags=["Rappels Gmail"], response_class=Response)
def export_reminders_ics(repo: Repository) -> Response:
    ics = export_confirmed_ics(repo)
    return Response(
        ics,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="smartnotify-rappels.ics"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/drafts/{draft_id}", tags=["Historique"])
def get_draft(draft_id: RecordId, repo: Repository) -> DraftView:
    return repo.draft(draft_id)


@router.patch("/drafts/{draft_id}", tags=["Historique"])
def edit_draft(draft_id: RecordId, body: DraftUpdate, repo: Repository) -> DraftView:
    return repo.edit_draft(draft_id, body)


@router.post("/drafts/{draft_id}/approve", tags=["Historique"])
def approve_draft(
    draft_id: RecordId, body: DraftApproval, repo: Repository
) -> DraftView:
    return repo.approve_draft(draft_id, body.version)


@router.post("/drafts/{draft_id}/reopen", tags=["Historique"])
def reopen_draft(
    draft_id: RecordId, body: DraftApproval, repo: Repository
) -> DraftView:
    return repo.reopen_draft(draft_id, body.version)


def gmail_delivery(repo: Repository):
    with httpx.Client(timeout=httpx.Timeout(35, connect=10), trust_env=False) as http:
        try:
            yield GmailDelivery(repo, http)
        except GmailAuthRequired as error:
            raise HTTPException(409, str(error)) from None
        except GmailError as error:
            raise HTTPException(502, str(error)) from None


Delivery = Annotated[GmailDelivery, Depends(gmail_delivery)]


@router.get("/drafts/{draft_id}/send", tags=["Gmail"])
def preview_gmail_delivery(draft_id: RecordId, delivery: Delivery) -> DraftDelivery:
    return delivery.preview(draft_id)


@router.post("/drafts/{draft_id}/authorize-send", tags=["Gmail"], status_code=204)
def authorize_gmail_delivery(draft_id: RecordId, delivery: Delivery) -> Response:
    delivery.authorize(draft_id)
    return Response(status_code=204)


@router.post("/drafts/{draft_id}/send", tags=["Gmail"])
def send_gmail_reply(
    draft_id: RecordId, body: DraftSend, delivery: Delivery
) -> DraftDelivery:
    return delivery.send(draft_id, body)


@router.post("/feedback", tags=["Historique"], status_code=201)
def add_feedback(body: FeedbackCreate, repo: Repository) -> FeedbackView:
    return repo.add_feedback(body)


@router.get("/preferences", tags=["Personnalisation"])
def read_preferences(repo: Repository) -> UserPreferencesSchema:
    prefs = get_user_preferences(repo.db, repo.user_id)
    return UserPreferencesSchema(
        language=prefs.language,
        timezone=prefs.timezone,
        training_opt_in=prefs.training_opt_in,
        keyword_rules=[
            KeywordRuleSchema(keyword=r.keyword, priority=r.priority)
            for r in prefs.keyword_rules
        ],
    )


@router.patch("/preferences", tags=["Personnalisation"])
def save_preferences(
    body: UserPreferencesSchema, repo: Repository
) -> UserPreferencesSchema:
    saved = update_user_preferences(
        repo,
        UserPreferencesData(
            language=body.language,
            timezone=body.timezone,
            training_opt_in=body.training_opt_in,
            keyword_rules=tuple(
                KeywordRule(keyword=r.keyword, priority=r.priority)
                for r in body.keyword_rules
            ),
        ),
    )
    return UserPreferencesSchema(
        language=saved.language,
        timezone=saved.timezone,
        training_opt_in=saved.training_opt_in,
        keyword_rules=[
            KeywordRuleSchema(keyword=r.keyword, priority=r.priority)
            for r in saved.keyword_rules
        ],
    )


@router.get("/vip/contacts", tags=["Personnalisation"])
def get_vip_contacts(repo: Repository) -> list[VipContactView]:
    return [VipContactView(**item) for item in list_vip_contacts(repo)]


@router.post("/vip/contacts", tags=["Personnalisation"], status_code=201)
def create_vip_contact(body: VipContactCreate, repo: Repository) -> VipContactView:
    return VipContactView(
        **add_vip_contact(repo, name=body.name, address=body.address)
    )


@router.delete(
    "/vip/contacts/{contact_id}", tags=["Personnalisation"], status_code=204
)
def remove_vip_contact(contact_id: RecordId, repo: Repository) -> Response:
    delete_vip_contact(repo, contact_id)
    return Response(status_code=204)


@router.get("/vip/companies", tags=["Personnalisation"])
def get_vip_companies(repo: Repository) -> list[VipCompanyView]:
    return [VipCompanyView(**item) for item in list_vip_companies(repo)]


@router.post("/vip/companies", tags=["Personnalisation"], status_code=201)
def create_vip_company(body: VipCompanyCreate, repo: Repository) -> VipCompanyView:
    return VipCompanyView(
        **add_vip_company(repo, name=body.name, domain=body.domain)
    )


@router.delete(
    "/vip/companies/{company_id}", tags=["Personnalisation"], status_code=204
)
def remove_vip_company(company_id: RecordId, repo: Repository) -> Response:
    delete_vip_company(repo, company_id)
    return Response(status_code=204)


@router.get("/classification/review-queue", tags=["Classification"])
def classification_review_queue(
    repo: Repository, limit: Limit = 20, offset: Offset = 0
) -> Page[MessageView]:
    return repo.messages(limit=limit, offset=offset, priority="review")


@router.get("/classification/insights", tags=["Classification"])
def classification_insights(repo: Repository) -> dict:
    return get_model_insights(repo.db, repo.user_id)


@router.post("/classification/train", tags=["Classification"])
def train_personal_model(repo: Repository) -> dict:
    consume_rate(repo.db, f"model-train:{repo.user_id}", limit=5, period=60)
    return train_user_model(repo.db, repo.user_id)


@router.post("/classification/rollback", tags=["Classification"])
def rollback_personal_model(repo: Repository) -> dict:
    consume_rate(repo.db, f"model-train:{repo.user_id}", limit=10, period=60)
    return rollback_user_model(repo.db, repo.user_id)


@router.post("/classification/reclassify", tags=["Classification"])
def reclassify_owner_history(repo: Repository) -> dict:
    consume_rate(repo.db, f"model-reclassify:{repo.user_id}", limit=5, period=60)
    queued = reclassify_uncorrected(repo.db, repo.user_id)
    counts = process_history(repo.db, repo.user_id)
    return {"requeued": queued, "classified": dict(counts)}


@router.get("/push/subscriptions", tags=["Web Push"])
def get_push_subscriptions(repo: Repository) -> list[dict]:
    return list_subscriptions(repo)


@router.post("/push/subscriptions", tags=["Web Push"], status_code=201)
def create_push_subscription(
    body: PushSubscriptionCreate, repo: Repository
) -> dict:
    consume_rate(repo.db, f"push-sub:{repo.user_id}", limit=10, period=60)
    return register_subscription(
        repo, endpoint=body.endpoint, p256dh=body.p256dh, auth=body.auth
    )


@router.delete("/push/subscriptions/{sub_id}", tags=["Web Push"], status_code=204)
def remove_push_subscription(sub_id: str, repo: Repository) -> Response:
    delete_subscription(repo, sub_id)
    return Response(status_code=204)


@router.post("/push/test", tags=["Web Push"])
def test_push_delivery(repo: Repository) -> dict:
    consume_rate(repo.db, f"push-test:{repo.user_id}", limit=5, period=60)
    return send_test_push(repo)


@router.post("/auth/mfa/enroll", tags=["Sécurité"])
def mfa_enroll(repo: Repository) -> dict:
    from app.models import User

    with repo.db.sessions() as session:
        user = session.get(User, repo.user_id)
        username = user.username if user else "smartnotify"
    return enroll_totp(repo, username)


@router.post("/auth/mfa/verify", tags=["Sécurité"])
def mfa_verify(body: MfaCodeInput, repo: Repository) -> dict:
    return activate_totp(repo, body.code)


@router.post("/auth/mfa/disable", tags=["Sécurité"])
def mfa_disable(body: MfaCodeInput, repo: Repository) -> dict:
    return disable_totp(repo, body.code)


@router.get("/privacy/retention", tags=["Confidentialité"])
def read_retention(repo: Repository) -> dict:
    return get_retention_policy(repo.db, repo.user_id)


@router.patch("/privacy/retention", tags=["Confidentialité"])
def update_retention(body: RetentionPolicyInput, repo: Repository) -> dict:
    return set_retention_policy(
        repo,
        raw_days=body.raw_days,
        normalized_days=body.normalized_days,
        attachment_days=body.attachment_days,
    )


@router.post("/privacy/retention/enforce", tags=["Confidentialité"])
def run_retention_now(repo: Repository) -> dict:
    consume_rate(repo.db, f"privacy-retention:{repo.user_id}", limit=5, period=60)
    return enforce_retention(repo.db, repo.user_id)


@router.get("/privacy/export", tags=["Confidentialité"])
def privacy_export(repo: Repository) -> dict:
    consume_rate(repo.db, f"privacy-export:{repo.user_id}", limit=5, period=60)
    return export_owner_data(repo)


@router.post("/privacy/purge", tags=["Confidentialité"])
def privacy_purge(body: PurgeRequestInput, repo: Repository) -> dict:
    consume_rate(repo.db, f"privacy-purge:{repo.user_id}", limit=3, period=60)
    return purge_owner_data(
        repo, password=body.password, confirm_phrase=body.confirm_phrase
    )


@router.get("/health/metrics", tags=["Observabilité"])
def owner_metrics(repo: Repository) -> dict:
    return technical_metrics(repo.db, repo.user_id)
