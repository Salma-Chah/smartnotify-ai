"""Lightweight technical observability (zero private message content or secrets)."""

from __future__ import annotations

from sqlalchemy import func, select

from app.db import HistoryDatabase
from app.file_extraction import current_rss_mb
from app.models import ProcessingJob


def technical_metrics(db: HistoryDatabase, user_id: str) -> dict:
    with db.sessions() as session:
        rows = session.execute(
            select(ProcessingJob.state, func.count(ProcessingJob.id))
            .where(ProcessingJob.user_id == user_id)
            .group_by(ProcessingJob.state)
        ).all()
    queue = {state: int(cnt) for state, cnt in rows}
    return {
        "rss_mb": current_rss_mb(),
        "queue": {
            "pending": queue.get("pending", 0),
            "running": queue.get("running", 0),
            "retry": queue.get("retry", 0),
            "done": queue.get("done", 0),
            "failed": queue.get("failed", 0),
        },
    }
