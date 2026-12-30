"""Entraînement Train/Validation/Test, comparaison Baseline vs Modèle, MLflow Tracking & Model Registry."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import joblib
import mlflow
import mlflow.sklearn
import numpy as np
import pandas as pd
import yaml
from mlflow.exceptions import MlflowException
from mlflow.models import infer_signature
from mlflow.tracking import MlflowClient
from sklearn.dummy import DummyClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, recall_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import FeatureUnion, make_pipeline

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.classification import features as build_features
from app.classification import normalize
from mlops.data_validation import DEFAULT_DATASET, validate_dataset

DEFAULT_PARAMS = REPO_ROOT / "params.yaml"
DEFAULT_TRACKING_URI = f"sqlite:///{(REPO_ROOT / 'mlops' / 'mlflow.db').as_posix()}"
DEFAULT_MODEL_NAME = "smartnotify-priority-classifier"
LABELS = ("P1", "P2", "P3", "review")


def load_params(params_path: Path = DEFAULT_PARAMS) -> dict:
    if params_path.exists():
        return yaml.safe_load(params_path.read_text(encoding="utf-8")) or {}
    return {
        "seed": 42,
        "val_size": 0.2,
        "test_size": 0.2,
        "logreg_c": 2.0,
        "max_iter": 1000,
        "min_val_p1_recall": 0.85,
        "experiment_name": "smartnotify-priority-classification",
        "registered_model_name": DEFAULT_MODEL_NAME,
    }


def prepare_splits(
    df: pd.DataFrame, *, val_size: float = 0.2, test_size: float = 0.2, seed: int = 42
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Séparation stratifiée stricte Train / Validation / Test pour éviter toute fuite."""
    work = df.copy()
    work["features_text"] = [
        build_features(normalize(str(text)), str(source), False)
        for text, source in zip(work["text"], work["source"], strict=True)
    ]

    train_val_df, test_df = train_test_split(
        work,
        test_size=test_size,
        random_state=seed,
        stratify=work["priority"],
    )
    relative_val = val_size / (1.0 - test_size)
    train_df, val_df = train_test_split(
        train_val_df,
        test_size=relative_val,
        random_state=seed,
        stratify=train_val_df["priority"],
    )
    return (
        train_df.reset_index(drop=True),
        val_df.reset_index(drop=True),
        test_df.reset_index(drop=True),
    )


def build_candidate_pipeline(logreg_c: float = 2.0, max_iter: int = 1000):
    return make_pipeline(
        FeatureUnion(
            [
                (
                    "words",
                    TfidfVectorizer(
                        ngram_range=(1, 2), sublinear_tf=True, min_df=1, max_features=6000
                    ),
                ),
                (
                    "chars",
                    TfidfVectorizer(
                        analyzer="char_wb",
                        ngram_range=(3, 5),
                        sublinear_tf=True,
                        min_df=2,
                        max_features=8000,
                    ),
                ),
            ]
        ),
        LogisticRegression(
            C=logreg_c,
            max_iter=max_iter,
            class_weight="balanced",
            random_state=42,
        ),
    )


def compute_metrics(y_true: pd.Series, y_pred: np.ndarray) -> dict[str, float]:
    present_labels = [lbl for lbl in LABELS if lbl in set(y_true) or lbl in set(y_pred)]
    acc = float(accuracy_score(y_true, y_pred))
    macro_f1 = float(
        f1_score(y_true, y_pred, labels=present_labels, average="macro", zero_division=0)
    )
    p1_mask = y_true == "P1"
    p1_recall = (
        float(recall_score(p1_mask, y_pred == "P1", zero_division=0))
        if p1_mask.any()
        else 1.0
    )
    p1_fn = int(((y_true == "P1") & (y_pred != "P1")).sum())
    return {
        "accuracy": round(acc, 4),
        "macro_f1": round(macro_f1, 4),
        "p1_recall": round(p1_recall, 4),
        "p1_false_negatives": float(p1_fn),
    }


def promote_model(
    client: MlflowClient, model_name: str, version: str
) -> dict[str, str | None]:
    """Promotion explicite vers l'alias 'champion' en conservant 'previous_champion' pour rollback."""
    previous_version: str | None = None
    try:
        current = client.get_model_version_by_alias(model_name, "champion")
        previous_version = str(current.version)
        if previous_version != str(version):
            client.set_registered_model_alias(
                model_name, "previous_champion", previous_version
            )
    except MlflowException:
        previous_version = None

    client.set_registered_model_alias(model_name, "champion", str(version))
    return {
        "model_name": model_name,
        "champion_version": str(version),
        "previous_champion_version": previous_version,
    }


def rollback_model(client: MlflowClient, model_name: str) -> dict[str, str]:
    """Retour explicite à la version 'previous_champion' dans MLflow Model Registry."""
    prev = client.get_model_version_by_alias(model_name, "previous_champion")
    current = client.get_model_version_by_alias(model_name, "champion")
    client.set_registered_model_alias(model_name, "champion", str(prev.version))
    client.set_registered_model_alias(model_name, "previous_champion", str(current.version))
    return {
        "model_name": model_name,
        "restored_champion_version": str(prev.version),
        "demoted_version": str(current.version),
    }


def run_training(
    *,
    dataset_path: Path = DEFAULT_DATASET,
    params_path: Path = DEFAULT_PARAMS,
    tracking_uri: str = DEFAULT_TRACKING_URI,
    artifacts_dir: Path = REPO_ROOT / "mlops" / "artifacts",
    promote: bool = True,
) -> dict:
    params = load_params(params_path)
    df, validation_summary = validate_dataset(dataset_path)
    train_df, val_df, test_df = prepare_splits(
        df,
        val_size=float(params.get("val_size", 0.2)),
        test_size=float(params.get("test_size", 0.2)),
        seed=int(params.get("seed", 42)),
    )

    artifacts_dir.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(tracking_uri)
    experiment_name = str(
        params.get("experiment_name", "smartnotify-priority-classification")
    )
    mlflow.set_experiment(experiment_name)
    model_name = str(params.get("registered_model_name", DEFAULT_MODEL_NAME))
    client = MlflowClient(tracking_uri=tracking_uri)

    # 1. Modèle de référence simple (Baseline)
    baseline = DummyClassifier(strategy="most_frequent")
    baseline.fit(train_df["features_text"], train_df["priority"])
    base_val_metrics = compute_metrics(
        val_df["priority"], baseline.predict(val_df["features_text"])
    )
    base_test_metrics = compute_metrics(
        test_df["priority"], baseline.predict(test_df["features_text"])
    )

    with mlflow.start_run(run_name="baseline-dummy-most-frequent") as base_run:
        mlflow.log_params(
            {
                "model_type": "DummyClassifier",
                "strategy": "most_frequent",
                "dataset_sha256": validation_summary["dataset_sha256"],
                "train_rows": len(train_df),
                "val_rows": len(val_df),
                "test_rows": len(test_df),
            }
        )
        mlflow.log_metrics({f"val_{k}": v for k, v in base_val_metrics.items()})
        mlflow.log_metrics({f"test_{k}": v for k, v in base_test_metrics.items()})
        baseline_run_id = base_run.info.run_id

    # 2. Modèle candidat TF-IDF + LogisticRegression
    logreg_c = float(params.get("logreg_c", 2.0))
    max_iter = int(params.get("max_iter", 1000))
    candidate = build_candidate_pipeline(logreg_c=logreg_c, max_iter=max_iter)
    candidate.fit(train_df["features_text"], train_df["priority"])

    val_pred = candidate.predict(val_df["features_text"])
    test_pred = candidate.predict(test_df["features_text"])
    cand_val_metrics = compute_metrics(val_df["priority"], val_pred)
    cand_test_metrics = compute_metrics(test_df["priority"], test_pred)

    cm_labels = [lbl for lbl in LABELS if lbl in set(test_df["priority"]) or lbl in set(test_pred)]
    cm_matrix = confusion_matrix(test_df["priority"], test_pred, labels=cm_labels).tolist()

    model_file = artifacts_dir / "candidate_model.joblib"
    joblib.dump(candidate, model_file)

    model_signature = {
        "inputs": [{"name": "features_text", "type": "string"}],
        "outputs": [
            {
                "name": "priority",
                "type": "string",
                "allowed_values": list(LABELS),
            }
        ],
    }
    signature_path = artifacts_dir / "model_signature.json"
    signature_path.write_text(
        json.dumps(model_signature, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    report = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "dataset_sha256": validation_summary["dataset_sha256"],
        "splits": {
            "train": len(train_df),
            "validation": len(val_df),
            "test": len(test_df),
        },
        "baseline": {
            "run_id": baseline_run_id,
            "val": base_val_metrics,
            "test": base_test_metrics,
        },
        "candidate": {
            "val": cand_val_metrics,
            "test": cand_test_metrics,
            "confusion_matrix": {"labels": cm_labels, "matrix": cm_matrix},
        },
        "beats_baseline_on_val": cand_val_metrics["macro_f1"] > base_val_metrics["macro_f1"],
    }

    with mlflow.start_run(run_name="candidate-tfidf-logreg") as cand_run:
        mlflow.log_params(
            {
                "model_type": "TfidfVectorizer+LogisticRegression",
                "logreg_c": logreg_c,
                "max_iter": max_iter,
                "seed": int(params.get("seed", 42)),
                "dataset_sha256": validation_summary["dataset_sha256"],
                "train_rows": len(train_df),
                "val_rows": len(val_df),
                "test_rows": len(test_df),
            }
        )
        mlflow.log_metrics({f"val_{k}": v for k, v in cand_val_metrics.items()})
        mlflow.log_metrics({f"test_{k}": v for k, v in cand_test_metrics.items()})
        mlflow.log_metric(
            "val_macro_f1_gain_over_baseline",
            round(cand_val_metrics["macro_f1"] - base_val_metrics["macro_f1"], 4),
        )
        mlflow.log_artifact(str(model_file), artifact_path="model")
        mlflow.log_artifact(str(signature_path), artifact_path="model")
        native_sig = infer_signature(
            val_df[["features_text"]].head(5),
            val_pred[:5],
        )
        mlflow.sklearn.log_model(
            candidate,
            name="sklearn_model",
            signature=native_sig,
            serialization_format=mlflow.sklearn.SERIALIZATION_FORMAT_CLOUDPICKLE,
        )

        report_path = artifacts_dir / "training_metrics.json"
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        mlflow.log_artifact(str(report_path), artifact_path="reports")
        cand_run_id = cand_run.info.run_id

    # 3. Enregistrement dans MLflow Model Registry + promotion explicite conditionnelle
    try:
        client.get_registered_model(model_name)
    except MlflowException:
        client.create_registered_model(
            model_name,
            description="Classifieur de priorité SmartNotify AI (P1/P2/P3/review).",
        )

    mv = client.create_model_version(
        name=model_name,
        source=f"runs:/{cand_run_id}/model",
        run_id=cand_run_id,
        description=(
            f"val_macro_f1={cand_val_metrics['macro_f1']}, "
            f"val_p1_recall={cand_val_metrics['p1_recall']}"
        ),
    )

    promotion_info = None
    min_p1_recall = float(params.get("min_val_p1_recall", 0.85))
    eligible = (
        report["beats_baseline_on_val"]
        and cand_val_metrics["p1_recall"] >= min_p1_recall
    )
    if promote and eligible:
        promotion_info = promote_model(client, model_name, str(mv.version))

    report["candidate"]["run_id"] = cand_run_id
    report["candidate"]["signature"] = model_signature
    report["registry"] = {
        "model_name": model_name,
        "registered_version": str(mv.version),
        "champion_uri": f"models:/{model_name}@champion",
        "eligible_for_promotion": eligible,
        "promotion": promotion_info,
    }
    (artifacts_dir / "training_metrics.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--params", type=Path, default=DEFAULT_PARAMS)
    parser.add_argument("--tracking-uri", default=DEFAULT_TRACKING_URI)
    parser.add_argument("--no-promote", action="store_true")
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("--model-name", default=DEFAULT_MODEL_NAME)
    args = parser.parse_args()

    if args.rollback:
        client = MlflowClient(tracking_uri=args.tracking_uri)
        print(
            json.dumps(
                rollback_model(client, args.model_name), ensure_ascii=False, indent=2
            )
        )
        return 0

    result = run_training(
        dataset_path=args.dataset,
        params_path=args.params,
        tracking_uri=args.tracking_uri,
        promote=not args.no_promote,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
