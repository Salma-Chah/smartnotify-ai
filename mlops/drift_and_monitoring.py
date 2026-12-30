"""Surveillance qualité ML : Evidently, contrôles statistiques personnalisés (PSI/TVD), simulation de dérive et évaluation différée."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.classification import ClassifierInput, local_classifier
from mlops.data_validation import DEFAULT_DATASET, validate_dataset

try:
    from evidently import DataDefinition, Dataset, Report  # type: ignore[import-not-found]
    from evidently.presets import DataDriftPreset  # type: ignore[import-not-found]

    _EVIDENTLY_AVAILABLE = True
except ImportError:
    _EVIDENTLY_AVAILABLE = False


def compute_psi(reference: np.ndarray, current: np.ndarray, bins: int = 5) -> float:
    """Population Stability Index (PSI) sur une variable numérique."""
    ref = np.asarray(reference, dtype=float)
    cur = np.asarray(current, dtype=float)
    if len(ref) == 0 or len(cur) == 0:
        return 0.0
    quantiles = np.linspace(0, 1, bins + 1)
    edges = np.unique(np.quantile(ref, quantiles))
    if len(edges) < 2:
        return 0.0
    edges[0] = -np.inf
    edges[-1] = np.inf
    ref_counts, _ = np.histogram(ref, bins=edges)
    cur_counts, _ = np.histogram(cur, bins=edges)
    eps = 1e-4
    ref_pct = np.clip(ref_counts / max(len(ref), 1), eps, 1.0)
    cur_pct = np.clip(cur_counts / max(len(cur), 1), eps, 1.0)
    psi = float(np.sum((cur_pct - ref_pct) * np.log(cur_pct / ref_pct)))
    return round(max(psi, 0.0), 4)


def compute_tvd(ref_series: pd.Series, cur_series: pd.Series) -> float:
    """Total Variation Distance (TVD) entre deux distributions catégorielles (0 = identique, 1 = disjoint)."""
    ref_dist = ref_series.value_counts(normalize=True)
    cur_dist = cur_series.value_counts(normalize=True)
    keys = set(ref_dist.index) | set(cur_dist.index)
    tvd = 0.5 * sum(abs(float(ref_dist.get(k, 0.0)) - float(cur_dist.get(k, 0.0))) for k in keys)
    return round(tvd, 4)


def simulate_drifted_batch() -> pd.DataFrame:
    """Simule un lot de production en dérive (pic d'alertes courtes anglophones/arabes + bruit)."""
    samples = [
        ("whatsapp", "en", "URGENT: server down now!!", "P1"),
        ("whatsapp", "en", "CRITICAL outage payment failed!", "P1"),
        ("telegram", "en", "ASAP call me 5 min", "P1"),
        ("telegram", "en", "Emergency: account locked", "P1"),
        ("whatsapp", "ar", "عاجل جدا توقف النظام الان", "P1"),
        ("whatsapp", "en", "Deadline in 10 min send file!", "P1"),
        ("telegram", "en", "Production alert 500 error", "P1"),
        ("whatsapp", "en", "Security breach detected!", "P1"),
        ("whatsapp", "en", "ok", "P3"),
        ("telegram", "en", "lol thx", "P3"),
        ("whatsapp", "en", "ping?", "review"),
        ("linkedin", "en", "Quick sync?", "P2"),
    ]
    rows = []
    clf = local_classifier()
    for source, lang, text, actual in samples:
        pred = clf.classify(
            ClassifierInput(
                source=source,
                content_state="content_available",
                content=text,
                language_hint=lang,
            )
        )
        rows.append(
            {
                "source": source,
                "language": lang,
                "text": text,
                "text_length": len(text),
                "predicted_priority": pred.priority,
                "confidence": round(float(pred.confidence), 4),
                "actual_priority": actual,
            }
        )
    return pd.DataFrame(rows)


def evaluate_delayed_ground_truth(df: pd.DataFrame) -> dict:
    """Évalue la performance réelle dès que `actual_priority` (vérité terrain différée) est disponible."""
    if "actual_priority" not in df.columns:
        return {"labeled_count": 0, "accuracy": None, "p1_recall": None}
    labeled = df[df["actual_priority"].notna()].copy()
    if labeled.empty:
        return {"labeled_count": 0, "accuracy": None, "p1_recall": None}
    acc = float((labeled["predicted_priority"] == labeled["actual_priority"]).mean())
    p1 = labeled[labeled["actual_priority"] == "P1"]
    p1_recall = (
        float((p1["predicted_priority"] == "P1").mean()) if not p1.empty else None
    )
    return {
        "labeled_count": len(labeled),
        "accuracy": round(acc, 4),
        "p1_recall": round(p1_recall, 4) if p1_recall is not None else None,
        "p1_false_negatives": int(
            ((labeled["actual_priority"] == "P1") & (labeled["predicted_priority"] != "P1")).sum()
        ),
    }


def load_sqlite_predictions(sqlite_path: Path) -> pd.DataFrame:
    if not sqlite_path.exists():
        return pd.DataFrame()
    conn = sqlite3.connect(sqlite_path)
    try:
        return pd.read_sql_query(
            """
            SELECT source, language, model_name, model_version,
                   predicted_priority, confidence, text_length,
                   latency_ms, actual_priority, is_drift_sample
            FROM ml_prediction_logs
            ORDER BY created_at DESC
            LIMIT 1000
            """,
            conn,
        )
    finally:
        conn.close()


def run_drift_monitoring(
    *,
    dataset_path: Path = DEFAULT_DATASET,
    sqlite_path: Path | None = None,
    simulate_drift: bool = False,
    psi_threshold: float = 0.20,
    artifacts_dir: Path = REPO_ROOT / "mlops" / "artifacts",
) -> dict:
    ref_raw, _ = validate_dataset(dataset_path)
    ref_df = pd.DataFrame(
        {
            "source": ref_raw["source"],
            "language": ref_raw["language"],
            "text": ref_raw["text"],
            "text_length": ref_raw["text"].str.len().astype(int),
            "predicted_priority": ref_raw["priority"],
        }
    )

    if simulate_drift:
        cur_df = simulate_drifted_batch()
        mode = "simulated_drift"
    elif sqlite_path is not None:
        cur_df = load_sqlite_predictions(sqlite_path)
        mode = "sqlite_production_logs"
    else:
        cur_df = ref_df.sample(min(30, len(ref_df)), random_state=42).copy()
        mode = "reference_control"

    if cur_df.empty:
        return {
            "status": "no_current_data",
            "mode": mode,
            "drift_detected": False,
        }

    psi_text_length = compute_psi(
        ref_df["text_length"].to_numpy(), cur_df["text_length"].to_numpy()
    )
    tvd_source = compute_tvd(ref_df["source"], cur_df["source"])
    tvd_language = compute_tvd(
        ref_df["language"].fillna("unknown"), cur_df["language"].fillna("unknown")
    )
    tvd_priority = compute_tvd(ref_df["predicted_priority"], cur_df["predicted_priority"])

    drift_detected = bool(
        psi_text_length >= psi_threshold
        or tvd_source >= 0.25
        or tvd_language >= 0.25
        or tvd_priority >= 0.25
    )

    artifacts_dir.mkdir(parents=True, exist_ok=True)
    evidently_html: str | None = None
    evidently_tests: list[dict[str, str]] = []
    if _EVIDENTLY_AVAILABLE:
        has_text = "text" in cur_df.columns and "text" in ref_df.columns
        cols = ["source", "language", "text_length", "predicted_priority"]
        if has_text:
            cols.append("text")
        data_def = DataDefinition(
            categorical_columns=["source", "language", "predicted_priority"],
            numerical_columns=["text_length"],
            text_columns=["text"] if has_text else [],
        )
        ref_ds = Dataset.from_pandas(ref_df[cols], data_definition=data_def)
        cur_ds = Dataset.from_pandas(cur_df[cols], data_definition=data_def)
        ev_report = Report(metrics=[DataDriftPreset()], include_tests=True)
        snapshot = ev_report.run(cur_ds, ref_ds)
        html_path = artifacts_dir / "evidently_drift_report.html"
        snapshot.save_html(str(html_path))
        evidently_html = str(html_path)
        snap_dict = snapshot.dict() if hasattr(snapshot, "dict") else {}
        for test_item in snap_dict.get("tests", []):
            evidently_tests.append(
                {
                    "name": str(test_item.get("name", "drift_test")),
                    "status": str(test_item.get("status", "UNKNOWN")),
                }
            )

    delayed_eval = evaluate_delayed_ground_truth(cur_df)
    summary = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "mode": mode,
        "reference_rows": len(ref_df),
        "current_rows": len(cur_df),
        "psi_threshold": psi_threshold,
        "statistical_checks": {
            "psi_text_length": psi_text_length,
            "tvd_source": tvd_source,
            "tvd_language": tvd_language,
            "tvd_priority": tvd_priority,
        },
        "drift_detected": drift_detected,
        "recommended_action": (
            "Ré-entraîner le modèle avec de nouveaux exemples validés et inspecter MLflow."
            if drift_detected
            else "Distribution stable, aucune action requise."
        ),
        "delayed_ground_truth_evaluation": delayed_eval,
        "evidently_available": _EVIDENTLY_AVAILABLE,
        "evidently_html_report": evidently_html,
        "evidently_tests": evidently_tests,
    }
    report_path = artifacts_dir / "drift_report.json"
    report_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--sqlite", type=Path, default=None)
    parser.add_argument("--simulate-drift", action="store_true")
    parser.add_argument("--psi-threshold", type=float, default=0.20)
    args = parser.parse_args()

    result = run_drift_monitoring(
        dataset_path=args.dataset,
        sqlite_path=args.sqlite,
        simulate_drift=args.simulate_drift,
        psi_threshold=args.psi_threshold,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
