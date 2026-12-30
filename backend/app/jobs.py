"""Durable queue with atomic leasing and bounded retries."""

from secrets import token_urlsafe
from time import time

from sqlalchemy import case, select, true, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.db import HistoryDatabase
from app.models import ConnectedSource, Message, ProcessingJob


def enqueue(session: Session, *, user_id: str, message_id: str, kind: str) -> None:
    session.execute(
        insert(ProcessingJob)
        .values(
            user_id=user_id,
            message_id=message_id,
            kind=kind,
            idempotency_key=f"{kind}:{message_id}",
            available_at=int(time()),
        )
        .on_conflict_do_nothing(
            index_elements=[ProcessingJob.user_id, ProcessingJob.idempotency_key]
        )
    )


def requeue_on_content_change(
    session: Session, *, user_id: str, message_id: str, kind: str
) -> None:
    """Enqueue or reset a finished job when late text/media extraction updates a message."""
    now = int(time())
    key = f"{kind}:{message_id}"
    updated = session.scalar(
        update(ProcessingJob)
        .where(
            ProcessingJob.user_id == user_id,
            ProcessingJob.idempotency_key == key,
            ProcessingJob.state.in_(("done", "failed")),
        )
        .values(
            state="pending",
            attempts=0,
            available_at=now,
            lease_token=None,
            lease_until=None,
        )
        .returning(ProcessingJob.id)
    )
    if updated is None:
        enqueue(session, user_id=user_id, message_id=message_id, kind=kind)


def claim_job(
    db: HistoryDatabase,
    kind: str,
    *,
    lease_seconds: int = 120,
    user_id: str | None = None,
    source_kinds: tuple[str, ...] | None = None,
) -> ProcessingJob | None:
    if lease_seconds <= 0:
        raise ValueError("La durée de réservation doit être positive.")
    now = int(time())
    ready = ("pending", "retry")
    owner = ProcessingJob.user_id == user_id if user_id is not None else true()
    source = (
        select(Message.id)
        .join(ConnectedSource, ConnectedSource.id == Message.source_id)
        .where(
            Message.id == ProcessingJob.message_id,
            ConnectedSource.kind.in_(source_kinds),
        )
        .exists()
        if source_kinds is not None
        else true()
    )
    candidate = (
        select(ProcessingJob.id)
        .where(
            ProcessingJob.kind == kind,
            owner,
            source,
            ProcessingJob.state.in_(ready),
            ProcessingJob.available_at <= now,
            ProcessingJob.attempts < ProcessingJob.max_attempts,
        )
        .order_by(ProcessingJob.available_at, ProcessingJob.id)
        .limit(1)
        .scalar_subquery()
    )
    with db.sessions.begin() as session:
        session.execute(
            update(ProcessingJob)
            .where(
                ProcessingJob.kind == kind,
                owner,
                source,
                ProcessingJob.state == "running",
                ProcessingJob.lease_until <= now,
            )
            .values(
                state=case(
                    (ProcessingJob.attempts >= ProcessingJob.max_attempts, "failed"),
                    else_="retry",
                ),
                lease_until=None,
                lease_token=None,
                available_at=now,
            )
        )
        return session.scalar(
            update(ProcessingJob)
            .where(ProcessingJob.id == candidate)
            .values(
                state="running",
                attempts=ProcessingJob.attempts + 1,
                lease_until=now + lease_seconds,
                lease_token=token_urlsafe(24),
            )
            .returning(ProcessingJob)
        )


def finish_job(
    db: HistoryDatabase, job_id: str, lease_token: str, *, succeeded: bool
) -> bool:
    with db.sessions.begin() as session:
        return finish_job_in(session, job_id, lease_token, succeeded=succeeded)


def finish_job_in(
    session: Session, job_id: str, lease_token: str, *, succeeded: bool
) -> bool:
    now = int(time())
    active = (
        ProcessingJob.id == job_id,
        ProcessingJob.state == "running",
        ProcessingJob.lease_token == lease_token,
        ProcessingJob.lease_until > now,
    )
    job = session.scalar(select(ProcessingJob).where(*active))
    if job is None:
        return False
    if succeeded:
        state, available_at = "done", now
    elif job.attempts >= job.max_attempts:
        state, available_at = "failed", now
    else:
        state, available_at = "retry", now + min(300, 5 * 2 ** (job.attempts - 1))
    saved_id = session.scalar(
        update(ProcessingJob)
        .where(*active)
        .values(
            state=state, available_at=available_at, lease_token=None, lease_until=None
        )
        .returning(ProcessingJob.id)
    )
    return saved_id is not None
