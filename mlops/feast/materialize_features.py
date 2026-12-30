"""Génère le fichier de caractéristiques offline pour Feast à partir du dataset synthétique."""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.classification import normalize, signals

from mlops.data_validation import DEFAULT_DATASET, validate_dataset


def build_feature_table(dataset_path: Path = DEFAULT_DATASET) -> pd.DataFrame:
    df, _ = validate_dataset(dataset_path)
    now = datetime.now(UTC)
    rows = []
    for idx, row in df.iterrows():
        norm = normalize(str(row["text"]))
        urgency, action = signals(norm)
        rows.append(
            {
                "message_id": f"msg_{idx:04d}",
                "event_timestamp": now,
                "source": str(row["source"]),
                "language": str(row["language"]),
                "text_length": len(str(row["text"])),
                "word_count": len(norm.split()),
                "urgency_flag": 1 if urgency == "high" else 0,
                "deadline_flag": 1 if action == "deadline" else 0,
                "vip_score": 1.0 if row["priority"] == "P1" else 0.0,
            }
        )
    return pd.DataFrame(rows)


def main() -> int:
    out_dir = Path(__file__).resolve().parent / "data"
    out_dir.mkdir(parents=True, exist_ok=True)
    features_df = build_feature_table()
    csv_path = out_dir / "message_features.csv"
    features_df.to_csv(csv_path, index=False)
    try:
        parquet_path = out_dir / "message_features.parquet"
        features_df.to_parquet(parquet_path, index=False)
        print(f"[OK] Features Feast écrites : {parquet_path} ({len(features_df)} lignes)")
    except (ImportError, OSError, ValueError):
        print(
            f"[OK] Features écrites en CSV ({csv_path}, {len(features_df)} lignes). "
            "Installer pyarrow pour l'export Parquet + `feast apply`."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
