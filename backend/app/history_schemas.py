"""HTTP contracts for the local history, independent from the audio API."""

from datetime import datetime
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    NaiveDatetime,
    StringConstraints,
    model_validator,
)

RecordId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
Priority = Literal["P1", "P2", "P3", "review"]
ContentState = Literal["content_available", "partial", "missing"]
MessageKind = Literal["text", "voice", "notification"]
SourceKind = Literal[
    "manual", "telegram", "gmail", "linkedin_notification", "whatsapp_business"
]
TaskState = Literal["open", "done", "cancelled"]
ReminderState = Literal["scheduled", "done", "cancelled"]
DraftState = Literal["generated", "edited", "saved", "approved", "cancelled"]
Item = TypeVar("Item")


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OrmOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[Item]):
    items: list[Item]
    total: int
    limit: int
    offset: int


class Login(StrictInput):
    username: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
    ]
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    totp_code: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=6, max_length=32)
        ]
        | None
    ) = None


class GmailWebOAuthStartRequest(StrictInput):
    login_hint: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)
        ]
        | None
    ) = None
    purpose: Literal["read", "send"] = "read"


class GmailWebOAuthStartView(BaseModel):
    authorize_url: str
    state: str
    expires_at: int
    scopes: list[str]


class GmailWebOAuthCallbackRequest(StrictInput):
    callback_url: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=10, max_length=4096)
    ]
    state: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=16, max_length=128)
    ]


class SessionInfo(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class MessageCreate(StrictInput):
    source_id: RecordId
    remote_id: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    conversation_ref: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
        ]
        | None
    ) = None
    kind: MessageKind = "text"
    subject: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)
        ]
        | None
    ) = None
    content: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, min_length=1, max_length=200_000),
        ]
        | None
    ) = None
    content_state: ContentState = "content_available"
    transcription_language: (
        Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}$")] | None
    ) = None
    received_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def consistent_content(self):
        if (self.content_state == "missing") != (self.content is None):
            raise ValueError(
                "Le contenu doit correspondre à son état de disponibilité."
            )
        if self.transcription_language and (
            self.kind != "voice" or self.content is None
        ):
            raise ValueError("Une langue de transcription exige un vocal transcrit.")
        return self


class MessageView(BaseModel):
    id: RecordId
    source_id: RecordId
    remote_id: str
    conversation_ref: str | None
    kind: MessageKind
    subject: str | None
    content: str | None
    content_state: ContentState
    transcription_language: str | None
    priority: Priority
    is_read: bool = False
    read_at: datetime | None = None
    is_handled: bool = False
    handled_at: datetime | None = None
    has_due: bool = False
    received_at: datetime


class MessageStateUpdate(StrictInput):
    is_read: Annotated[bool, Field(strict=True)] | None = None
    is_handled: Annotated[bool, Field(strict=True)] | None = None

    @model_validator(mode="after")
    def at_least_one(self):
        if self.is_read is None and self.is_handled is None:
            raise ValueError("Indique au moins is_read ou is_handled.")
        return self


class AttachmentView(BaseModel):
    id: RecordId
    filename: str | None
    media_type: str
    size_bytes: int
    download_url: str | None = None


class ClassificationView(OrmOutput):
    priority: Priority
    confidence: float
    model: str
    urgency: Literal["high", "normal", "low"] | None = None
    action_type: Literal["reply", "meeting", "deadline", "task", "none"] | None = None
    reason: str | None = None
    language: str | None = None


class VoiceView(BaseModel):
    download_url: str
    media_type: str
    size_bytes: int
    duration_seconds: float
    transcribed_at: datetime | None


class NotificationView(BaseModel):
    event: Literal[
        "private_message",
        "connection_request",
        "connection_accepted",
        "news",
        "job_alert",
    ]
    actor: str | None = None
    company: str | None = None
    url: str | None = None


class ExtractionView(BaseModel):
    id: RecordId
    attachment_id: RecordId
    modality: Literal["pdf", "image", "audio", "text"]
    state: Literal[
        "pending",
        "processing",
        "extracted",
        "partial",
        "missing",
        "failed",
        "unsupported",
    ]
    extractor_version: str
    text: str | None = None
    provenance: list[dict[str, object]] = Field(default_factory=list)
    language: str | None = None
    confidence: float | None = None
    page_count: int | None = None
    duration_seconds: float | None = None
    error_code: str | None = None
    warnings: list[str] = Field(default_factory=list)
    updated_at: datetime


class MessageDetail(MessageView):
    attachments: list[AttachmentView]
    classifications: list[ClassificationView]
    draft_ids: list[RecordId]
    voice: VoiceView | None = None
    sender: str | None = None
    origin_url: str | None = None
    notification: NotificationView | None = None
    extractions: list[ExtractionView] = Field(default_factory=list)


class SourceView(BaseModel):
    id: RecordId
    kind: SourceKind
    label: str
    enabled: bool


class ConnectorCapabilitiesView(BaseModel):
    source_kind: SourceKind
    collects: list[str]
    can_sync: bool
    can_receive_media: bool
    can_send_confirmed: bool
    send_mode: Literal["confirmed_api", "copy_only"]
    scopes: list[str]
    limits: str


class ConnectorStatusView(BaseModel):
    id: RecordId
    kind: SourceKind
    label: str
    enabled: bool
    status: Literal["connected", "paused", "auth_required", "degraded", "unpaired"]
    last_sync_at: datetime | None = None
    lag_seconds: int | None = None
    last_error: str | None = None
    pending_jobs: int = 0
    failed_jobs: int = 0
    message_count: int = 0
    capabilities: ConnectorCapabilitiesView


class TaskView(BaseModel):
    id: RecordId
    message_id: RecordId | None
    title: str
    state: TaskState
    due_at: datetime | None


class UnifiedTaskView(BaseModel):
    id: RecordId
    message_id: RecordId | None = None
    source_kind: SourceKind
    source_label: str
    title: str
    kind: Literal["meeting", "deadline", "task"]
    task_state: TaskState
    reminder_state: Literal["review", "scheduled", "due", "done", "cancelled", "none"]
    due_at: datetime | None = None
    fire_at: datetime | None = None
    date_only: bool = False
    note: str | None = None
    version: int = 1
    sync_state: str = "local_only"
    delivery_authority: str = "local"


class ReminderView(OrmOutput):
    id: RecordId
    task_id: RecordId
    state: ReminderState
    fire_at: datetime


class GmailReminderView(BaseModel):
    id: RecordId
    message_id: RecordId
    title: str
    kind: Literal["meeting", "deadline"]
    state: Literal["review", "scheduled", "due", "dismissed", "cancelled"]
    due_at: datetime | None
    fire_at: datetime | None
    date_only: bool
    note: str | None
    mobile_state: Literal["sending", "sent", "failed", "unknown"] | None = None
    stable_id: str | None = None
    version: int = 1
    sync_state: Literal[
        "local_only",
        "pending_sync",
        "synced",
        "sync_failed",
        "sync_unknown",
        "blocked_cloud_active",
    ] = "local_only"
    synced_version: int = 0
    cloud_state: str | None = None
    delivery_authority: Literal[
        "local",
        "handover_to_cloud",
        "cloud",
        "handover_to_local",
        "suspended",
    ] = "local"


class GmailReminderDate(StrictInput):
    local_due_at: NaiveDatetime
    expected_version: Annotated[int, Field(strict=True, ge=1, lt=2**31)] | None = None


class GmailMobileReminders(StrictInput):
    enabled: Annotated[bool, Field(strict=True)]


class GmailReminderAuthorityView(BaseModel):
    authority: Literal[
        "local",
        "handover_to_cloud",
        "cloud",
        "handover_to_local",
        "suspended",
    ]
    source_id: str | None = None
    sync_channel_ready: bool = False
    reason: str | None = None
    updated_at: str | None = None
    mobile_enabled: bool = False
    pending_outbox: int = 0


class GmailReminderOffsetsView(StrictInput):
    meeting_minutes: Annotated[int, Field(strict=True, ge=1, le=1440)] = 30
    deadline_hours: Annotated[int, Field(strict=True, ge=1, le=168)] = 24
    date_only_hour: Annotated[int, Field(strict=True, ge=0, le=23)] = 9
    date_only_minute: Annotated[int, Field(strict=True, ge=0, le=59)] = 0


class DraftView(BaseModel):
    id: RecordId
    message_id: RecordId
    body: str
    state: DraftState
    version: int
    updated_at: datetime


class DraftUpdate(StrictInput):
    body: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20_000)
    ]
    version: Annotated[int, Field(strict=True, ge=1, lt=2**31)]
    state: Literal["edited", "saved"] = "edited"


class DraftSummary(BaseModel):
    id: RecordId
    subject: str | None
    state: DraftState


class ChannelDraftSummary(BaseModel):
    id: RecordId
    message_id: RecordId
    source_kind: SourceKind
    subject: str | None = None
    state: DraftState
    version: int
    delivery_mode: Literal["gmail_confirmed", "copy_only"]
    updated_at: datetime


class DraftGenerateRequest(StrictInput):
    tone: Literal["professionnel", "concis", "cordial"] = "professionnel"
    language: Literal["auto", "fr", "en", "ar"] = "auto"


class ManualTaskCreate(StrictInput):
    title: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)
    ]
    local_due_at: NaiveDatetime | None = None
    message_id: RecordId | None = None
    kind: Literal["meeting", "deadline"] = "deadline"


class DraftApproval(StrictInput):
    version: Annotated[int, Field(strict=True, ge=1, lt=2**31)]


class DraftSend(DraftApproval):
    recipient: Annotated[str, StringConstraints(min_length=3, max_length=254)]


class DraftDelivery(BaseModel):
    state: Literal[
        "authorization_required", "ready", "sending", "sent", "failed", "unknown"
    ]
    recipient: str | None = None
    sender: str | None = None


class PriorityUpdate(StrictInput):
    priority: Priority
    note: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, min_length=1, max_length=4_000),
        ]
        | None
    ) = None
    allow_training: Annotated[bool, Field(strict=True)] = False


class FeedbackCreate(StrictInput):
    message_id: RecordId
    priority: Priority
    note: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, min_length=1, max_length=4_000),
        ]
        | None
    ) = None
    allow_training: Annotated[bool, Field(strict=True)] = False


class KeywordRuleSchema(StrictInput):
    keyword: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)
    ]
    priority: Literal["P1", "P2", "P3"]


class UserPreferencesSchema(StrictInput):
    language: Literal["fr", "en", "ar"] = "fr"
    timezone: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=3, max_length=64)
    ] = "Africa/Casablanca"
    training_opt_in: Annotated[bool, Field(strict=True)] = False
    keyword_rules: list[KeywordRuleSchema] = Field(default_factory=list, max_length=50)


class VipContactCreate(StrictInput):
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)
    ]
    address: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)
        ]
        | None
    ) = None


class VipContactView(BaseModel):
    id: RecordId
    name: str
    address: str | None = None


class VipCompanyCreate(StrictInput):
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)
    ]
    domain: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)
        ]
        | None
    ) = None


class VipCompanyView(BaseModel):
    id: RecordId
    name: str
    domain: str | None = None


class PushSubscriptionCreate(StrictInput):
    endpoint: Annotated[str, StringConstraints(min_length=12, max_length=1024)]
    p256dh: Annotated[str, StringConstraints(min_length=16, max_length=256)]
    auth: Annotated[str, StringConstraints(min_length=8, max_length=128)]


class MfaCodeInput(StrictInput):
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=6, max_length=32)]


class RetentionPolicyInput(StrictInput):
    raw_days: Annotated[int, Field(strict=True, ge=1, le=365)] = 30
    normalized_days: Annotated[int, Field(strict=True, ge=1, le=730)] = 90
    attachment_days: Annotated[int, Field(strict=True, ge=1, le=365)] = 30


class PurgeRequestInput(StrictInput):
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]
    confirm_phrase: Annotated[str, StringConstraints(min_length=1, max_length=100)]


class FeedbackView(OrmOutput):
    id: RecordId
    message_id: RecordId
    priority: Priority
    created_at: datetime
