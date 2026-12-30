"""Définition Feast (parcours complémentaire) des caractéristiques ML de SmartNotify AI."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

try:
    from feast import Entity, FeatureView, Field, FileSource  # type: ignore[import-not-found]
    from feast.types import Float32, Int64, String  # type: ignore[import-not-found]

    DATA_PATH = Path(__file__).resolve().parent / "data" / "message_features.parquet"

    message_entity = Entity(
        name="message_id",
        join_keys=["message_id"],
        description="Identifiant unique d'un message synthétique SmartNotify AI.",
    )

    message_source = FileSource(
        name="smartnotify_message_features_source",
        path=str(DATA_PATH),
        timestamp_field="event_timestamp",
    )

    message_priority_features = FeatureView(
        name="message_priority_features",
        entities=[message_entity],
        ttl=timedelta(days=30),
        schema=[
            Field(name="source", dtype=String),
            Field(name="language", dtype=String),
            Field(name="text_length", dtype=Int64),
            Field(name="word_count", dtype=Int64),
            Field(name="urgency_flag", dtype=Int64),
            Field(name="deadline_flag", dtype=Int64),
            Field(name="vip_score", dtype=Float32),
        ],
        online=True,
        source=message_source,
    )
except ImportError:  # pragma: no cover - Feast est un parcours complémentaire optionnel
    message_entity = None
    message_priority_features = None
