"""Validation des datasets et des journaux de prédictions avec Pandera."""

from __future__ import annotations

import argparse
import json
from hashlib import sha256
from pathlib import Path

import pandas as pd
import pandera.pandas as pa

ALLOWED_SPLITS = ["train", "val", "validation", "test"]
ALLOWED_LANGUAGES = ["fr", "en", "ar", "dar"]
ALLOWED_PRIORITIES = ["P1", "P2", "P3", "review"]
ALLOWED_SOURCES = ["gmail", "telegram", "whatsapp", "whatsapp_business", "linkedin", "manual"]

DATASET_SCHEMA = pa.DataFrameSchema(
    {
        "split": pa.Column(
            str,
            checks=pa.Check.isin(ALLOWED_SPLITS),
            nullable=False,
        ),
        "language": pa.Column(
            str,
            checks=pa.Check.isin(ALLOWED_LANGUAGES),
            nullable=False,
        ),
        "priority": pa.Column(
            str,
            checks=pa.Check.isin(ALLOWED_PRIORITIES),
            nullable=False,
        ),
        "source": pa.Column(
            str,
            checks=pa.Check.isin(ALLOWED_SOURCES),
            nullable=False,
        ),
        "text": pa.Column(
            str,
            checks=[
                pa.Check.str_length(min_value=8, max_value=8000),
                pa.Check(lambda s: s.str.strip().str.len() >= 8, error="Texte vide"),
            ],
            nullable=False,
        ),
    },
    strict=True,
    coerce=True,
)

PREDICTION_LOG_SCHEMA = pa.DataFrameSchema(
    {
        "source": pa.Column(str, checks=pa.Check.isin(ALLOWED_SOURCES), nullable=False),
        "model_name": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "model_version": pa.Column(str, checks=pa.Check.str_length(min_value=1), nullable=False),
        "predicted_priority": pa.Column(
            str, checks=pa.Check.isin(ALLOWED_PRIORITIES), nullable=False
        ),
        "confidence": pa.Column(
            float, checks=pa.Check.in_range(0.0, 1.0), nullable=False
        ),
        "text_length": pa.Column(int, checks=pa.Check.ge(0), nullable=False),
        "latency_ms": pa.Column(float, checks=pa.Check.ge(0.0), nullable=False),
    },
    strict=False,
    coerce=True,
)

DEFAULT_DATASET = (
    Path(__file__).resolve().parents[1]
    / "backend"
    / "app"
    / "classification_examples.tsv"
)


def validate_dataset(dataset_path: Path = DEFAULT_DATASET) -> tuple[pd.DataFrame, dict]:
    """Charge et valide le jeu de données TSV avec Pandera."""
    if not dataset_path.exists():
        raise FileNotFoundError(f"Dataset introuvable : {dataset_path}")
    df = pd.read_csv(dataset_path, sep="\t", dtype=str)
    validated = DATASET_SCHEMA.validate(df, lazy=True)

    # Contrôles complémentaires de qualité (équilibre minimal des classes)
    counts = validated["priority"].value_counts().to_dict()
    for required_class in ("P1", "P2", "P3"):
        if counts.get(required_class, 0) < 10:
            raise ValueError(
                f"Classe {required_class} sous-représentée ({counts.get(required_class, 0)} < 10)."
            )

    summary = {
        "status": "valid",
        "dataset_path": str(dataset_path),
        "dataset_sha256": sha256(dataset_path.read_bytes()).hexdigest(),
        "rows": len(validated),
        "priority_counts": {k: int(v) for k, v in counts.items()},
        "language_counts": {
            k: int(v) for k, v in validated["language"].value_counts().to_dict().items()
        },
        "source_counts": {
            k: int(v) for k, v in validated["source"].value_counts().to_dict().items()
        },
    }
    return validated, summary


def validate_prediction_logs(df: pd.DataFrame) -> pd.DataFrame:
    """Valide un DataFrame issu de la table SQLite ml_prediction_logs avec Pandera."""
    return PREDICTION_LOG_SCHEMA.validate(df, lazy=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    _, summary = validate_dataset(args.dataset)
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
