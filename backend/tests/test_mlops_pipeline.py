"""Tests end-to-end MLOps : API ML protégée par clé API, SQLite logs, Prometheus, Pandera, MLflow Registry/rollback, dérive et Feast."""

from __future__ import annotations

import sys
from pathlib import Path

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from mlflow.tracking import MlflowClient

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.config import Settings
from app.db import HistoryDatabase, upgrade_database
from app.main import create_app
from mlops.data_validation import validate_dataset
from mlops.drift_and_monitoring import run_drift_monitoring
from mlops.feast.materialize_features import build_feature_table
from mlops.prefect_flows import smartnotify_monitoring_flow
from mlops.train_and_register import rollback_model, run_training


def _make_client(tmp_path: Path, api_key: str = "test-mlops-api-key-123456") -> tuple[TestClient, HistoryDatabase]:
    db = HistoryDatabase(tmp_path / "mlops_test.sqlite3", Fernet.generate_key().decode("ascii"))
    upgrade_database(db)
    app = create_app(
        settings=Settings(api_key=api_key),
        history_database=db,
        inbound_webhooks=False,
    )
    return TestClient(app), db


def test_ml_predict_api_key_sqlite_logging_feedback_and_prometheus(tmp_path: Path):
    client, db = _make_client(tmp_path)
    try:
        # 1. Refus sans clé API
        r_unauth = client.post(
            "/api/v1/ml/predict",
            json={"source": "gmail", "text": "Urgent: production incident right now"},
        )
        assert r_unauth.status_code == 401

        headers = {"X-API-Key": "test-mlops-api-key-123456"}
        # 2. Prédiction autorisée + journalisation SQLite avec version du modèle
        r_pred = client.post(
            "/api/v1/ml/predict",
            headers=headers,
            json={
                "source": "gmail",
                "subject": "Incident urgent",
                "text": "Incident de production critique, merci d'intervenir immédiatement avant midi.",
                "language_hint": "fr",
            },
        )
        assert r_pred.status_code == 200
        body = r_pred.json()
        assert body["priority"] == "P1"
        assert body["model_name"] == "smartnotify-priority-classifier"
        assert body["model_version"]
        pred_id = body["prediction_id"]

        # 3. Enregistrement de la vérité terrain différée
        r_fb = client.post(
            "/api/v1/ml/feedback",
            headers=headers,
            json={"prediction_id": pred_id, "actual_priority": "P1"},
        )
        assert r_fb.status_code == 200
        fb = r_fb.json()
        assert fb["matched"] is True
        assert fb["labeled_count"] == 1
        assert fb["labeled_accuracy"] == 1.0

        # 4. Liste SQLite des prédictions et métriques
        r_list = client.get("/api/v1/ml/predictions", headers=headers)
        assert r_list.status_code == 200
        listing = r_list.json()
        assert listing["total_returned"] == 1
        assert listing["labeled_accuracy"] == 1.0
        assert listing["labeled_p1_recall"] == 1.0

        # 5. Endpoint Prometheus /metrics
        r_metrics = client.get("/metrics")
        assert r_metrics.status_code == 200
        text = r_metrics.text
        assert "smartnotify_ml_predictions_total" in text
        assert "smartnotify_http_requests_total" in text
        assert "smartnotify_ml_labeled_accuracy" in text
        assert "smartnotify_process_rss_mb" in text
    finally:
        db.engine.dispose()


def test_pandera_validation_and_mlflow_train_promote_rollback(tmp_path: Path):
    df, summary = validate_dataset()
    assert summary["status"] == "valid"
    assert summary["rows"] >= 100
    assert len(df) == summary["rows"]

    tracking_uri = f"sqlite:///{(tmp_path / 'mlflow_test.db').as_posix()}"
    artifacts_dir = tmp_path / "artifacts"

    # Run 1 -> enregistré v1 et promu 'champion'
    res1 = run_training(
        tracking_uri=tracking_uri,
        artifacts_dir=artifacts_dir,
        promote=True,
    )
    assert res1["splits"]["train"] > 0
    assert res1["splits"]["validation"] > 0
    assert res1["splits"]["test"] > 0
    assert res1["beats_baseline_on_val"] is True
    assert res1["registry"]["registered_version"] == "1"
    assert res1["registry"]["promotion"]["champion_version"] == "1"

    # Run 2 -> enregistré v2 et promu 'champion', v1 devient 'previous_champion'
    res2 = run_training(
        tracking_uri=tracking_uri,
        artifacts_dir=artifacts_dir,
        promote=True,
    )
    assert res2["registry"]["registered_version"] == "2"
    assert res2["registry"]["promotion"]["champion_version"] == "2"
    assert res2["registry"]["promotion"]["previous_champion_version"] == "1"

    # Rollback explicite -> v1 redevient 'champion'
    client = MlflowClient(tracking_uri=tracking_uri)
    rb = rollback_model(client, res2["registry"]["model_name"])
    assert rb["restored_champion_version"] == "1"
    assert rb["demoted_version"] == "2"
    assert str(client.get_model_version_by_alias(res2["registry"]["model_name"], "champion").version) == "1"

    # Hot-reload FastAPI après rollback -> la version active passe à mlflow-v1@champion
    api_client, db = _make_client(tmp_path)
    try:
        headers = {"X-API-Key": "test-mlops-api-key-123456"}
        r_reload = api_client.post(
            "/api/v1/ml/reload",
            headers=headers,
            json={"tracking_uri": tracking_uri},
        )
        assert r_reload.status_code == 200
        reloaded = r_reload.json()
        assert reloaded["model_version"] == "mlflow-v1@champion"
        assert reloaded["artifact_uri"] == "models:/smartnotify-priority-classifier@champion"
    finally:
        db.engine.dispose()


def test_drift_simulation_prefect_flow_and_feast_features(tmp_path: Path):
    drift = run_drift_monitoring(
        simulate_drift=True,
        artifacts_dir=tmp_path / "drift_artifacts",
    )
    assert drift["mode"] == "simulated_drift"
    assert drift["drift_detected"] is True
    assert drift["evidently_available"] is True
    assert isinstance(drift["evidently_tests"], list)
    assert drift["delayed_ground_truth_evaluation"]["labeled_count"] == 12
    assert (tmp_path / "drift_artifacts" / "drift_report.json").exists()
    assert (tmp_path / "drift_artifacts" / "evidently_drift_report.html").exists()

    flow_out = smartnotify_monitoring_flow(simulate_drift=True)
    assert flow_out["drift_report"]["drift_detected"] is True

    features_df = build_feature_table()
    assert len(features_df) >= 100
    assert {"message_id", "event_timestamp", "source", "text_length", "urgency_flag"} <= set(
        features_df.columns
    )
