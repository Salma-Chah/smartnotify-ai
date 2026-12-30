"""API-key protected ML prediction endpoints, SQLite prediction logging, and Prometheus metrics."""

from __future__ import annotations

import hmac
from time import perf_counter
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import desc, func, select
from sqlalchemy.exc import SQLAlchemyError

from app.classification import ClassifierInput, local_classifier
from app.db import HistoryDatabase
from app.file_extraction import current_rss_mb
from app.history_auth import consume_rate
from app.history_schemas import Priority
from app.models import MlPredictionLog, ProcessingJob, utcnow

try:
    from prometheus_client import (
        CONTENT_TYPE_LATEST,
        CollectorRegistry,
        Counter,
        Gauge,
        Histogram,
        generate_latest,
    )

    _PROM_AVAILABLE = True
except ImportError:  # pragma: no cover - fallback when prometheus-client is not installed
    _PROM_AVAILABLE = False
    CONTENT_TYPE_LATEST = "text/plain; version=0.0.4; charset=utf-8"


class _MetricsState:
    def __init__(self) -> None:
        if _PROM_AVAILABLE:
            self.registry = CollectorRegistry()
            self.http_requests = Counter(
                "smartnotify_http_requests_total",
                "Total HTTP requests handled by SmartNotify API",
                ["method", "path", "status"],
                registry=self.registry,
            )
            self.http_duration = Histogram(
                "smartnotify_http_request_duration_seconds",
                "HTTP request duration in seconds",
                ["method", "path"],
                registry=self.registry,
            )
            self.predictions_total = Counter(
                "smartnotify_ml_predictions_total",
                "Total ML priority predictions served",
                ["priority", "model_version", "source"],
                registry=self.registry,
            )
            self.prediction_latency = Histogram(
                "smartnotify_ml_prediction_latency_seconds",
                "ML prediction latency in seconds",
                ["model_version"],
                registry=self.registry,
            )
            self.feedback_total = Counter(
                "smartnotify_ml_feedback_total",
                "Total delayed ground-truth labels received",
                ["matched"],
                registry=self.registry,
            )
            self.labeled_accuracy = Gauge(
                "smartnotify_ml_labeled_accuracy",
                "Accuracy computed on SQLite logged predictions with delayed ground truth",
                registry=self.registry,
            )
            self.rss_memory_mb = Gauge(
                "smartnotify_process_rss_mb",
                "Resident Set Size (RSS) memory usage of the API process in MB",
                registry=self.registry,
            )
            self.queue_jobs = Gauge(
                "smartnotify_queue_jobs",
                "Current number of background processing jobs by state",
                ["state"],
                registry=self.registry,
            )
            self.logged_predictions = Gauge(
                "smartnotify_ml_logged_predictions_total",
                "Total predictions currently persisted in SQLite",
                registry=self.registry,
            )
        else:  # pragma: no cover
            self.registry = None

    def observe_http(self, method: str, path: str, status: int, duration_s: float) -> None:
        if not _PROM_AVAILABLE:
            return
        self.http_requests.labels(method=method, path=path, status=str(status)).inc()
        self.http_duration.labels(method=method, path=path).observe(duration_s)

    def observe_prediction(
        self, priority: str, model_version: str, source: str, latency_s: float
    ) -> None:
        if not _PROM_AVAILABLE:
            return
        self.predictions_total.labels(
            priority=priority, model_version=model_version, source=source
        ).inc()
        self.prediction_latency.labels(model_version=model_version).observe(latency_s)

    def observe_feedback(self, matched: bool, accuracy: float | None) -> None:
        if not _PROM_AVAILABLE:
            return
        self.feedback_total.labels(matched="true" if matched else "false").inc()
        if accuracy is not None:
            self.labeled_accuracy.set(accuracy)

    def render(self, db: HistoryDatabase | None) -> bytes:
        if not _PROM_AVAILABLE:
            return b"# prometheus_client not installed\n"
        self.rss_memory_mb.set(current_rss_mb())
        if db is not None:
            try:
                with db.sessions() as session:
                    rows = session.execute(
                        select(ProcessingJob.state, func.count(ProcessingJob.id)).group_by(
                            ProcessingJob.state
                        )
                    ).all()
                    counts = {state: int(cnt) for state, cnt in rows}
                    for state in ("pending", "running", "retry", "done", "failed"):
                        self.queue_jobs.labels(state=state).set(counts.get(state, 0))

                    total_preds = session.scalar(select(func.count(MlPredictionLog.id))) or 0
                    self.logged_predictions.set(int(total_preds))

                    labeled = session.scalars(
                        select(MlPredictionLog).where(
                            MlPredictionLog.actual_priority.is_not(None)
                        )
                    ).all()
                    if labeled:
                        hits = sum(
                            1
                            for item in labeled
                            if item.predicted_priority == item.actual_priority
                        )
                        self.labeled_accuracy.set(round(hits / len(labeled), 4))
            except SQLAlchemyError:
                # Never fail /metrics if the DB is not yet migrated or unavailable.
                return generate_latest(self.registry)
        return generate_latest(self.registry)


METRICS = _MetricsState()

ml_router = APIRouter(prefix="/api/v1/ml", tags=["ml"])
metrics_router = APIRouter(tags=["monitoring"])


class MlPredictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["gmail", "telegram", "whatsapp", "linkedin", "manual"] = "manual"
    subject: str = Field(default="", max_length=500)
    text: str = Field(..., min_length=1, max_length=8000)
    language_hint: Literal["fr", "en", "ar"] | None = None
    has_attachment: bool = False
    vip: bool = False
    is_drift_sample: bool = False


class MlPredictResponse(BaseModel):
    prediction_id: str
    priority: Priority
    confidence: float
    urgency: str
    action_type: str
    reason: str
    language: str | None
    model_name: str
    model_version: str
    latency_ms: float


class MlFeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prediction_id: str = Field(..., min_length=8, max_length=64)
    actual_priority: Priority


class MlFeedbackResponse(BaseModel):
    prediction_id: str
    predicted_priority: Priority
    actual_priority: Priority
    matched: bool
    labeled_count: int
    labeled_accuracy: float


def _require_ml_api_key(
    request: Request, x_api_key: str | None = Header(default=None)
) -> None:
    expected = getattr(request.app.state, "api_key", None)
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Configurer SMARTNOTIFY_API_KEY pour activer l'API ML.",
        )
    if not x_api_key or not hmac.compare_digest(x_api_key.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Clé API absente ou incorrecte.")
    db: HistoryDatabase | None = getattr(request.app.state, "history_database", None)
    if db is not None:
        consume_rate(db, f"ml_api:{expected}", limit=120, period=60)


def _active_model_version() -> tuple[str, str]:
    clf = local_classifier()
    return ("smartnotify-priority-classifier", clf.version)


@ml_router.post(
    "/predict",
    response_model=MlPredictResponse,
    dependencies=[Depends(_require_ml_api_key)],
)
def predict_priority(
    payload: MlPredictRequest, request: Request
) -> MlPredictResponse:
    started = perf_counter()
    clf = local_classifier()
    prediction = clf.classify(
        ClassifierInput(
            source=payload.source,
            content_state="content_available",
            subject=payload.subject,
            content=payload.text,
            language_hint=payload.language_hint,
            has_attachment=payload.has_attachment,
            vip=payload.vip,
        )
    )
    elapsed_s = perf_counter() - started
    latency_ms = round(elapsed_s * 1000.0, 3)
    model_name, model_version = _active_model_version()

    db: HistoryDatabase | None = getattr(request.app.state, "history_database", None)
    if db is None:
        raise HTTPException(
            status_code=503, detail="Base SQLite indisponible pour journaliser la prédiction."
        )

    record = MlPredictionLog(
        source=payload.source,
        language=prediction.language,
        model_name=model_name,
        model_version=model_version,
        predicted_priority=prediction.priority,
        confidence=round(float(prediction.confidence), 4),
        urgency=prediction.urgency,
        action_type=prediction.action_type,
        text_length=len(payload.text),
        latency_ms=latency_ms,
        is_drift_sample=payload.is_drift_sample,
    )
    with db.sessions.begin() as session:
        session.add(record)
        session.flush()
        pred_id = record.id

    METRICS.observe_prediction(
        priority=prediction.priority,
        model_version=model_version,
        source=payload.source,
        latency_s=elapsed_s,
    )
    return MlPredictResponse(
        prediction_id=pred_id,
        priority=prediction.priority,
        confidence=round(float(prediction.confidence), 4),
        urgency=prediction.urgency,
        action_type=prediction.action_type,
        reason=prediction.reason,
        language=prediction.language,
        model_name=model_name,
        model_version=model_version,
        latency_ms=latency_ms,
    )


@ml_router.post(
    "/feedback",
    response_model=MlFeedbackResponse,
    dependencies=[Depends(_require_ml_api_key)],
)
def record_ground_truth(
    payload: MlFeedbackRequest, request: Request
) -> MlFeedbackResponse:
    db: HistoryDatabase | None = getattr(request.app.state, "history_database", None)
    if db is None:
        raise HTTPException(status_code=503, detail="Base SQLite indisponible.")

    with db.sessions.begin() as session:
        record = session.get(MlPredictionLog, payload.prediction_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Prédiction introuvable.")
        record.actual_priority = payload.actual_priority
        record.feedback_at = utcnow()
        session.flush()

        predicted = record.predicted_priority
        matched = predicted == payload.actual_priority
        labeled = session.scalars(
            select(MlPredictionLog).where(MlPredictionLog.actual_priority.is_not(None))
        ).all()
        labeled_count = len(labeled)
        hits = sum(1 for item in labeled if item.predicted_priority == item.actual_priority)
        accuracy = round(hits / labeled_count, 4) if labeled_count else 0.0

    METRICS.observe_feedback(matched=matched, accuracy=accuracy)
    return MlFeedbackResponse(
        prediction_id=payload.prediction_id,
        predicted_priority=predicted,  # type: ignore[arg-type]
        actual_priority=payload.actual_priority,
        matched=matched,
        labeled_count=labeled_count,
        labeled_accuracy=accuracy,
    )


@ml_router.get("/predictions", dependencies=[Depends(_require_ml_api_key)])
def list_predictions(request: Request, limit: int = 50) -> dict:
    db: HistoryDatabase | None = getattr(request.app.state, "history_database", None)
    if db is None:
        raise HTTPException(status_code=503, detail="Base SQLite indisponible.")
    bounded = max(1, min(limit, 200))
    with db.sessions() as session:
        rows = session.scalars(
            select(MlPredictionLog)
            .order_by(desc(MlPredictionLog.created_at))
            .limit(bounded)
        ).all()
        labeled = session.scalars(
            select(MlPredictionLog).where(MlPredictionLog.actual_priority.is_not(None))
        ).all()

    labeled_count = len(labeled)
    accuracy = (
        round(
            sum(1 for r in labeled if r.predicted_priority == r.actual_priority)
            / labeled_count,
            4,
        )
        if labeled_count
        else None
    )
    p1_true = [r for r in labeled if r.actual_priority == "P1"]
    p1_recall = (
        round(
            sum(1 for r in p1_true if r.predicted_priority == "P1") / len(p1_true), 4
        )
        if p1_true
        else None
    )
    return {
        "total_returned": len(rows),
        "labeled_count": labeled_count,
        "labeled_accuracy": accuracy,
        "labeled_p1_recall": p1_recall,
        "items": [
            {
                "id": r.id,
                "created_at": r.created_at.isoformat(),
                "source": r.source,
                "language": r.language,
                "model_name": r.model_name,
                "model_version": r.model_version,
                "predicted_priority": r.predicted_priority,
                "confidence": r.confidence,
                "actual_priority": r.actual_priority,
                "latency_ms": r.latency_ms,
                "is_drift_sample": r.is_drift_sample,
            }
            for r in rows
        ],
    }


@metrics_router.get("/metrics", include_in_schema=False)
def prometheus_metrics(request: Request) -> Response:
    db: HistoryDatabase | None = getattr(request.app.state, "history_database", None)
    return Response(content=METRICS.render(db), media_type=CONTENT_TYPE_LATEST)
