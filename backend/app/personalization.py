"""Owner-scoped personalization: preferences, VIP rules, safe opt-in training, and rollback."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from typing import Literal

from cryptography.fernet import InvalidToken
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.sqlite import insert

from app.classification import (
    KeywordRule,
    LocalClassifier,
    evaluate,
    load_examples,
    local_classifier,
)
from app.db import HistoryDatabase
from app.history import Conflict, HistoryRepository
from app.jobs import requeue_on_content_change
from app.models import (
    ConnectedSource,
    Feedback,
    Message,
    Preference,
    VipCompany,
    VipContact,
    utcnow,
)

PREF_USER_SETTINGS = "classification.user_settings"
PREF_ACTIVE_MODEL = "classification.user_model.active"
PREF_PREVIOUS_MODEL = "classification.user_model.previous"
PREF_MODEL_MANIFEST = "classification.user_model.manifest"

MIN_TRAINING_EXAMPLES = 6
MIN_DISTINCT_CLASSES = 2


@dataclass(frozen=True)
class UserPreferencesData:
    language: str = "fr"
    timezone: str = "Africa/Casablanca"
    training_opt_in: bool = False
    keyword_rules: tuple[KeywordRule, ...] = ()


def _read_pref(db: HistoryDatabase, user_id: str, key: str) -> dict | None:
    with db.sessions() as session:
        row = session.scalar(
            select(Preference).where(
                Preference.user_id == user_id, Preference.key == key
            )
        )
        if row is None:
            return None
        try:
            return json.loads(db.decrypt(row.value_ciphertext))
        except (InvalidToken, ValueError):
            return None


def _write_pref(
    session, db: HistoryDatabase, user_id: str, key: str, value: dict
) -> None:
    cipher = db.encrypt(json.dumps(value, ensure_ascii=True))
    stmt = insert(Preference).values(
        user_id=user_id, key=key, value_ciphertext=cipher
    )
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=[Preference.user_id, Preference.key],
            set_={"value_ciphertext": cipher},
        )
    )


def get_user_preferences(db: HistoryDatabase, user_id: str) -> UserPreferencesData:
    data = _read_pref(db, user_id, PREF_USER_SETTINGS)
    if not data:
        return UserPreferencesData()
    rules = tuple(
        KeywordRule(keyword=str(r["keyword"]), priority=r["priority"])
        for r in data.get("keyword_rules", [])
        if isinstance(r, dict)
        and r.get("keyword")
        and r.get("priority") in {"P1", "P2", "P3"}
    )
    return UserPreferencesData(
        language=str(data.get("language", "fr")),
        timezone=str(data.get("timezone", "Africa/Casablanca")),
        training_opt_in=bool(data.get("training_opt_in", False)),
        keyword_rules=rules,
    )


def update_user_preferences(
    repo: HistoryRepository, prefs: UserPreferencesData
) -> UserPreferencesData:
    payload = {
        "language": prefs.language,
        "timezone": prefs.timezone,
        "training_opt_in": prefs.training_opt_in,
        "keyword_rules": [
            {"keyword": r.keyword.strip()[:80], "priority": r.priority}
            for r in prefs.keyword_rules[:50]
            if r.keyword.strip()
        ],
    }
    with repo.db.sessions.begin() as session:
        _write_pref(session, repo.db, repo.user_id, PREF_USER_SETTINGS, payload)
        repo.audit(session, "preferences.updated")
    return get_user_preferences(repo.db, repo.user_id)


def list_vip_contacts(repo: HistoryRepository) -> list[dict]:
    with repo.db.sessions() as session:
        rows = session.scalars(
            repo.owned(VipContact).order_by(VipContact.created_at)
        ).all()
        return [
            {
                "id": r.id,
                "name": repo.db.decrypt(r.name_ciphertext),
                "address": repo.db.decrypt(r.address_ciphertext)
                if r.address_ciphertext
                else None,
            }
            for r in rows
        ]


def add_vip_contact(
    repo: HistoryRepository, *, name: str, address: str | None = None
) -> dict:
    with repo.db.sessions.begin() as session:
        row = VipContact(
            user_id=repo.user_id,
            name_ciphertext=repo.db.encrypt(name.strip()[:150]),
            address_ciphertext=repo.db.encrypt(address.strip()[:254])
            if address and address.strip()
            else None,
        )
        session.add(row)
        session.flush()
        repo.audit(session, "vip.contact_added", row.id)
        return {"id": row.id, "name": name.strip()[:150], "address": address}


def delete_vip_contact(repo: HistoryRepository, contact_id: str) -> None:
    with repo.db.sessions.begin() as session:
        row = repo.get(session, VipContact, contact_id)
        session.delete(row)
        repo.audit(session, "vip.contact_deleted", contact_id)


def list_vip_companies(repo: HistoryRepository) -> list[dict]:
    with repo.db.sessions() as session:
        rows = session.scalars(
            repo.owned(VipCompany).order_by(VipCompany.created_at)
        ).all()
        return [
            {
                "id": r.id,
                "name": repo.db.decrypt(r.name_ciphertext),
                "domain": repo.db.decrypt(r.domain_ciphertext)
                if r.domain_ciphertext
                else None,
            }
            for r in rows
        ]


def add_vip_company(
    repo: HistoryRepository, *, name: str, domain: str | None = None
) -> dict:
    with repo.db.sessions.begin() as session:
        row = VipCompany(
            user_id=repo.user_id,
            name_ciphertext=repo.db.encrypt(name.strip()[:150]),
            domain_ciphertext=repo.db.encrypt(domain.strip().casefold()[:254])
            if domain and domain.strip()
            else None,
        )
        session.add(row)
        session.flush()
        repo.audit(session, "vip.company_added", row.id)
        return {
            "id": row.id,
            "name": name.strip()[:150],
            "domain": domain.strip().casefold()[:254] if domain else None,
        }


def delete_vip_company(repo: HistoryRepository, company_id: str) -> None:
    with repo.db.sessions.begin() as session:
        row = repo.get(session, VipCompany, company_id)
        session.delete(row)
        repo.audit(session, "vip.company_deleted", company_id)


def _extract_training_feedback(
    db: HistoryDatabase, user_id: str
) -> list[tuple[str, str, str, float]]:
    """Collect strictly owner-scoped feedback rows explicitly consented for training."""
    samples: list[tuple[str, str, str, float]] = []
    with db.sessions() as session:
        rows = session.execute(
            select(Feedback, Message, ConnectedSource.kind)
            .join(Message, Message.id == Feedback.message_id)
            .join(ConnectedSource, ConnectedSource.id == Message.source_id)
            .where(
                Feedback.user_id == user_id,
                Message.user_id == user_id,
                Feedback.priority.in_(("P1", "P2", "P3")),
            )
            .order_by(Feedback.created_at.desc())
        ).all()
        seen_messages: set[str] = set()
        for fb, msg, source_kind in rows:
            if msg.id in seen_messages:
                continue
            allow = False
            if fb.note_ciphertext:
                try:
                    meta = json.loads(db.decrypt(fb.note_ciphertext))
                    if isinstance(meta, dict):
                        allow = bool(meta.get("allow_training", False))
                except (InvalidToken, ValueError):
                    allow = False
            if not allow:
                continue
            subject = db.decrypt(msg.subject_ciphertext) if msg.subject_ciphertext else ""
            content = db.decrypt(msg.content_ciphertext) if msg.content_ciphertext else ""
            combined = f"{subject}\n{content}".strip()
            if not combined:
                continue
            seen_messages.add(msg.id)
            # Weight user feedback modestly (2.0) while preserving P1 stability.
            samples.append((combined, source_kind, fb.priority, 2.0))
    return samples


def load_owner_classifier(db: HistoryDatabase, user_id: str) -> LocalClassifier:
    """Load owner's encrypted JSON personalized model if valid, else fallback to baseline."""
    raw = _read_pref(db, user_id, PREF_ACTIVE_MODEL)
    if not raw:
        return local_classifier()
    try:
        return LocalClassifier.from_safe_dict(raw)
    except (ValueError, KeyError, TypeError):
        return local_classifier()


def train_user_model(
    db: HistoryDatabase,
    user_id: str,
    *,
    force_allow_p1_drop: bool = False,
) -> dict:
    """Opt-in per-user training with diversity gate, P1 protection, encrypted JSON manifest, and rollback."""
    prefs = get_user_preferences(db, user_id)
    if not prefs.training_opt_in:
        return {
            "status": "opt_out",
            "promoted": False,
            "reason": "L’entraînement personnalisé est désactivé dans les préférences (opt-in requis).",
        }

    samples = _extract_training_feedback(db, user_id)
    distinct_classes = {label for _, _, label, _ in samples}
    if (
        len(samples) < MIN_TRAINING_EXAMPLES
        or len(distinct_classes) < MIN_DISTINCT_CLASSES
    ):
        return {
            "status": "insufficient_data",
            "promoted": False,
            "eligible_feedback": len(samples),
            "min_required": MIN_TRAINING_EXAMPLES,
            "distinct_classes": len(distinct_classes),
            "reason": (
                f"Pas assez de corrections consenties ({len(samples)}/{MIN_TRAINING_EXAMPLES}, "
                f"{len(distinct_classes)}/{MIN_DISTINCT_CLASSES} classes). "
                "Les règles personnelles explicables restent actives."
            ),
        }

    baseline = local_classifier()
    baseline_eval = evaluate(baseline)
    version = f"user-{user_id[:8]}-{utcnow().strftime('%Y%m%d%H%M%S')}"
    candidate = LocalClassifier(
        load_examples(), version=version, extra_training=samples
    )
    candidate_eval = evaluate(candidate)

    # Promotion gate: refuse P1 recall regression unless explicitly overridden.
    if (
        candidate_eval["p1_recall"] < baseline_eval["p1_recall"]
        and not force_allow_p1_drop
    ):
        return {
            "status": "rejected_p1_regression",
            "promoted": False,
            "reason": "Candidat rejeté : dégradation du rappel P1 sur le jeu de référence.",
            "baseline_metrics": {
                "p1_recall": baseline_eval["p1_recall"],
                "macro_f1": baseline_eval["macro_f1"],
                "coverage": baseline_eval["coverage"],
            },
            "candidate_metrics": {
                "p1_recall": candidate_eval["p1_recall"],
                "macro_f1": candidate_eval["macro_f1"],
                "coverage": candidate_eval["coverage"],
            },
        }

    previous_active = _read_pref(db, user_id, PREF_ACTIVE_MODEL)
    manifest = {
        "active_version": candidate.version,
        "previous_version": previous_active.get("version")
        if isinstance(previous_active, dict)
        else baseline.version,
        "trained_at": utcnow().isoformat(),
        "feedback_count": len(samples),
        "baseline_metrics": {
            "p1_recall": baseline_eval["p1_recall"],
            "macro_f1": baseline_eval["macro_f1"],
            "coverage": baseline_eval["coverage"],
            "p1_false_negatives": baseline_eval["p1_false_negatives"],
        },
        "candidate_metrics": {
            "p1_recall": candidate_eval["p1_recall"],
            "macro_f1": candidate_eval["macro_f1"],
            "coverage": candidate_eval["coverage"],
            "p1_false_negatives": candidate_eval["p1_false_negatives"],
        },
    }
    repo = HistoryRepository(db, user_id)
    with db.sessions.begin() as session:
        if previous_active is not None:
            _write_pref(session, db, user_id, PREF_PREVIOUS_MODEL, previous_active)
        _write_pref(
            session, db, user_id, PREF_ACTIVE_MODEL, candidate.to_safe_dict()
        )
        _write_pref(session, db, user_id, PREF_MODEL_MANIFEST, manifest)
        repo.audit(session, "classification.model_promoted")

    return {
        "status": "promoted",
        "promoted": True,
        "version": candidate.version,
        "feedback_count": len(samples),
        "baseline_metrics": manifest["baseline_metrics"],
        "candidate_metrics": manifest["candidate_metrics"],
    }


def rollback_user_model(db: HistoryDatabase, user_id: str) -> dict:
    """Restore previous user model or fall back cleanly to baseline."""
    previous = _read_pref(db, user_id, PREF_PREVIOUS_MODEL)
    active = _read_pref(db, user_id, PREF_ACTIVE_MODEL)
    if active is None:
        raise Conflict("Aucun modèle personnalisé actif à annuler.")

    repo = HistoryRepository(db, user_id)
    with db.sessions.begin() as session:
        if previous is not None:
            _write_pref(session, db, user_id, PREF_ACTIVE_MODEL, previous)
            session.execute(
                delete(Preference).where(
                    Preference.user_id == user_id,
                    Preference.key == PREF_PREVIOUS_MODEL,
                )
            )
            restored_version = str(previous.get("version", local_classifier().version))
        else:
            session.execute(
                delete(Preference).where(
                    Preference.user_id == user_id,
                    Preference.key.in_(
                        (PREF_ACTIVE_MODEL, PREF_PREVIOUS_MODEL, PREF_MODEL_MANIFEST)
                    ),
                )
            )
            restored_version = local_classifier().version
        repo.audit(session, "classification.model_rolled_back")
    return {"status": "rolled_back", "active_version": restored_version}


def reclassify_uncorrected(
    db: HistoryDatabase, user_id: str, *, limit: int = 100
) -> int:
    """Selectively requeue non-manual, non-feedback messages for reclassification."""
    count = 0
    with db.sessions.begin() as session:
        ids = session.scalars(
            select(Message.id)
            .where(
                Message.user_id == user_id,
                Message.priority_manual.is_(False),
                Message.content_state != "missing",
                ~select(Feedback.id)
                .where(
                    Feedback.message_id == Message.id, Feedback.user_id == user_id
                )
                .exists(),
            )
            .order_by(Message.received_at.desc())
            .limit(limit)
        ).all()
        for mid in ids:
            requeue_on_content_change(
                session, user_id=user_id, message_id=mid, kind="classify_message"
            )
            count += 1
    return count


def get_model_insights(db: HistoryDatabase, user_id: str) -> dict:
    """Expose model version, training eligibility, metrics, and unlabeled distribution rates."""
    prefs = get_user_preferences(db, user_id)
    active_clf = load_owner_classifier(db, user_id)
    baseline_clf = local_classifier()
    is_personalized = active_clf.version != baseline_clf.version
    samples = _extract_training_feedback(db, user_id)
    distinct = len({label for _, _, label, _ in samples})
    manifest = _read_pref(db, user_id, PREF_MODEL_MANIFEST)

    if not prefs.training_opt_in:
        training_status: Literal["ready", "insufficient_data", "opt_out"] = "opt_out"
    elif len(samples) >= MIN_TRAINING_EXAMPLES and distinct >= MIN_DISTINCT_CLASSES:
        training_status = "ready"
    else:
        training_status = "insufficient_data"

    with db.sessions() as session:
        rows = session.execute(
            select(Message.priority, func.count(Message.id))
            .where(Message.user_id == user_id)
            .group_by(Message.priority)
        ).all()
    dist = Counter({prio: int(cnt) for prio, cnt in rows})
    total_msgs = sum(dist.values())
    rates = {
        label: round(dist.get(label, 0) / total_msgs, 4) if total_msgs else 0.0
        for label in ("P1", "P2", "P3", "review")
    }
    return {
        "active_version": active_clf.version,
        "baseline_version": baseline_clf.version,
        "is_personalized": is_personalized,
        "can_rollback": is_personalized,
        "training_opt_in": prefs.training_opt_in,
        "training_status": training_status,
        "eligible_feedback_count": len(samples),
        "min_required_feedback": MIN_TRAINING_EXAMPLES,
        "keyword_rules_count": len(prefs.keyword_rules),
        "manifest": manifest,
        "unlabeled_history_rates": {
            "note": "Taux observés sur historique non étiqueté (ne mesure pas l’accuracy réelle).",
            "total_messages": total_msgs,
            "rates": rates,
        },
    }
