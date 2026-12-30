"""Tests de personnalisation, règles VIP/mots-clés, entraînement opt-in sécurisé et rollback."""

from __future__ import annotations

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.classification import (
    ClassifierInput,
    KeywordRule,
    LocalClassifier,
    evaluate,
    local_classifier,
)
from app.db import HistoryDatabase, upgrade_database
from app.history import HistoryRepository
from app.history_auth import create_user
from app.history_schemas import MessageCreate
from app.main import create_app
from app.models import ConnectedSource, Preference
from app.personalization import (
    PREF_ACTIVE_MODEL,
    load_owner_classifier,
)

PASSWORD = "local-personalization-test"


def test_expanded_baseline_evaluation_and_safe_json_roundtrip():
    report = evaluate()
    assert report["evaluation_messages"] >= 25
    assert "dar" in report["by_language"]
    assert "whatsapp_business" in report["by_source"]
    assert report["p1_recall"] >= 0.9
    assert report["p1_false_negatives"] == 0
    assert report["dataset_sha256"]
    assert report["seed"] == 14

    # Safe JSON serialization/deserialization without pickle
    clf = local_classifier()
    exported = clf.to_safe_dict()
    rebuilt = LocalClassifier.from_safe_dict(exported)
    sample = ClassifierInput(
        "whatsapp_business",
        "content_available",
        content="Salam urgent 3afak khassna nvalider le dossier PFE avant 18h lyoum.",
    )
    assert rebuilt.classify(sample).priority == clf.classify(sample).priority

    # Reject incompatible schema safely
    bad = {**exported, "schema": "untrusted-v99"}
    try:
        LocalClassifier.from_safe_dict(bad)
        raise AssertionError("Should reject incompatible model schema")
    except ValueError:
        pass


def test_keyword_rules_protect_p1_and_detect_conflicts():
    clf = local_classifier()
    # Rule P3 conflicting with high urgency -> MUST route to 'review', NEVER silently downgrade P1!
    conflict = clf.classify(
        ClassifierInput(
            "gmail",
            "content_available",
            content="Incident de production urgent. Merci d'intervenir immédiatement sur le serveur.",
            keyword_rules=(KeywordRule(keyword="serveur", priority="P3"),),
        )
    )
    assert conflict.priority == "review"
    assert "Conflit" in conflict.reason

    # Non-conflicting rule P1 on PFE keyword -> applies cleanly with clear reason
    boosted = clf.classify(
        ClassifierInput(
            "gmail",
            "content_available",
            content="Voici une mise à jour concernant le planning de la soutenance PFE.",
            keyword_rules=(KeywordRule(keyword="soutenance pfe", priority="P1"),),
        )
    )
    assert boosted.priority == "P1"
    assert "Règle personnelle" in boosted.reason


def test_full_opt_in_training_isolation_reclassify_rollback_and_fallback(tmp_path):
    db = HistoryDatabase(tmp_path / "personal.sqlite3", Fernet.generate_key().decode())
    try:
        upgrade_database(db)
        user_a = create_user(db, "user-a", PASSWORD)
        user_b = create_user(db, "user-b", PASSWORD)

        with TestClient(create_app(history_database=db)) as client:
            def login_as(username: str) -> dict[str, str]:
                r = client.post(
                    "/api/v1/auth/login",
                    json={"username": username, "password": PASSWORD},
                )
                return {"Authorization": f"Bearer {r.json()['access_token']}"}

            ha = login_as("user-a")
            hb = login_as("user-b")

            # 1. VIP CRUD & ownership isolation
            vip_c = client.post(
                "/api/v1/vip/contacts",
                headers=ha,
                json={"name": "Professeur Encadrant", "address": "prof@univ.example"},
            )
            assert vip_c.status_code == 201
            cid = vip_c.json()["id"]
            assert client.delete(f"/api/v1/vip/contacts/{cid}", headers=hb).status_code == 404
            assert len(client.get("/api/v1/vip/contacts", headers=ha).json()) == 1

            vip_co = client.post(
                "/api/v1/vip/companies",
                headers=ha,
                json={"name": "TechCorp", "domain": "techcorp.example"},
            )
            assert vip_co.status_code == 201
            assert client.delete(f"/api/v1/vip/companies/{vip_co.json()['id']}", headers=hb).status_code == 404

            # 2. Opt-out by default -> training refused
            insights_initial = client.get("/api/v1/classification/insights", headers=ha).json()
            assert insights_initial["training_status"] == "opt_out"
            assert client.post("/api/v1/classification/train", headers=ha).json()["status"] == "opt_out"

            # Enable opt-in & keyword rule (does not erase history)
            pref_res = client.patch(
                "/api/v1/preferences",
                headers=ha,
                json={
                    "language": "fr",
                    "timezone": "Africa/Casablanca",
                    "training_opt_in": True,
                    "keyword_rules": [{"keyword": "jury pfe", "priority": "P1"}],
                },
            )
            assert pref_res.status_code == 200
            assert pref_res.json()["training_opt_in"] is True

            # Insufficient data -> honest status, rules still active
            assert (
                client.post("/api/v1/classification/train", headers=ha).json()["status"]
                == "insufficient_data"
            )

            # 3. Seed 6 synthetic messages for user_a and correct them with allow_training=True
            repo_a = HistoryRepository(db, user_a)
            with db.sessions() as s:
                src_a = s.scalar(
                    select(ConnectedSource.id).where(
                        ConnectedSource.user_id == user_a,
                        ConnectedSource.kind == "manual",
                    )
                )
            samples = [
                ("s1", "Urgent : rapport PFE à envoyer aujourd'hui avant 17h.", "P1"),
                ("s2", "Dernier délai pour confirmer l'entretien technique ce soir.", "P1"),
                ("s3", "Merci de proposer un créneau pour le point projet jeudi prochain.", "P2"),
                ("s4", "Peux-tu relire la présentation de l'équipe d'ici vendredi ?", "P2"),
                ("s5", "Newsletter hebdomadaire des offres promotionnelles pour info uniquement.", "P3"),
                ("s6", "Confirmation d'archive reçue, aucune action requise merci.", "P3"),
            ]
            msg_ids = []
            for rid, body, label in samples:
                m, _ = repo_a.add_message(
                    MessageCreate(source_id=src_a, remote_id=rid, content=body)
                )
                msg_ids.append((m.id, label))

            # Use both PATCH /priority and POST /feedback (they must stay synchronized!)
            for idx, (mid, label) in enumerate(msg_ids):
                if idx % 2 == 0:
                    r = client.patch(
                        f"/api/v1/messages/{mid}/priority",
                        headers=ha,
                        json={"priority": label, "allow_training": True},
                    )
                    assert r.status_code == 200 and r.json()["priority"] == label
                else:
                    r = client.post(
                        "/api/v1/feedback",
                        headers=ha,
                        json={"message_id": mid, "priority": label, "allow_training": True},
                    )
                    assert r.status_code == 201
                    assert client.get(f"/api/v1/messages/{mid}", headers=ha).json()["priority"] == label

            # 4. Train user_a candidate -> promoted! User B remains strictly isolated on baseline!
            train_res = client.post("/api/v1/classification/train", headers=ha).json()
            assert train_res["status"] == "promoted" and train_res["promoted"] is True
            assert train_res["version"].startswith(f"user-{user_a[:8]}")

            insights_a = client.get("/api/v1/classification/insights", headers=ha).json()
            insights_b = client.get("/api/v1/classification/insights", headers=hb).json()
            assert insights_a["is_personalized"] is True
            assert insights_b["is_personalized"] is False
            assert insights_b["eligible_feedback_count"] == 0

            # 5. Unseen message + selective reclassification preserves manual labels
            unseen, _ = repo_a.add_message(
                MessageCreate(
                    source_id=src_a,
                    remote_id="unseen-1",
                    content="Le jury PFE demande la version finale pour validation.",
                )
            )
            recls = client.post("/api/v1/classification/reclassify", headers=ha).json()
            assert recls["requeued"] == 1  # Only unseen-1 (the 6 manual messages are untouched!)
            assert client.get(f"/api/v1/messages/{unseen.id}", headers=ha).json()["priority"] == "P1"

            # 6. Rollback restores baseline cleanly
            rb = client.post("/api/v1/classification/rollback", headers=ha).json()
            assert rb["status"] == "rolled_back"
            assert rb["active_version"] == local_classifier().version
            assert client.get("/api/v1/classification/insights", headers=ha).json()["is_personalized"] is False

        # 7. Corrupted model artifact in DB -> automatic safe fallback to baseline
        with db.sessions.begin() as s:
            s.add(
                Preference(
                    user_id=user_b,
                    key=PREF_ACTIVE_MODEL,
                    value_ciphertext=db.encrypt('{"schema": "broken"}'),
                )
            )
        assert load_owner_classifier(db, user_b).version == local_classifier().version
    finally:
        db.engine.dispose()
