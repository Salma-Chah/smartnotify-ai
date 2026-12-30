"""Orchestration MLOps avec Prefect : validation Pandera -> entraînement & MLflow -> monitoring dérive."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "backend"))

try:
    from prefect import flow, task  # type: ignore[import-not-found]

    _PREFECT_AVAILABLE = True
except ImportError:
    _PREFECT_AVAILABLE = False

    def task(*_args, **_kwargs):
        def _decorator(fn):
            return fn

        return _decorator

    def flow(*_args, **_kwargs):
        def _decorator(fn):
            return fn

        return _decorator


from mlops.data_validation import DEFAULT_DATASET, validate_dataset
from mlops.drift_and_monitoring import run_drift_monitoring
from mlops.train_and_register import DEFAULT_TRACKING_URI, run_training


@task(name="validate-dataset-pandera", retries=1)
def task_validate_data(dataset_path: Path) -> dict:
    _, summary = validate_dataset(dataset_path)
    return summary


@task(name="train-and-register-mlflow", retries=1)
def task_train_and_register(
    dataset_path: Path, tracking_uri: str, promote: bool
) -> dict:
    return run_training(
        dataset_path=dataset_path, tracking_uri=tracking_uri, promote=promote
    )


@task(name="monitor-drift-evidently", retries=1)
def task_monitor_drift(
    dataset_path: Path, sqlite_path: Path | None, simulate_drift: bool
) -> dict:
    return run_drift_monitoring(
        dataset_path=dataset_path,
        sqlite_path=sqlite_path,
        simulate_drift=simulate_drift,
    )


@flow(name="smartnotify-training-pipeline", validate_parameters=True)
def smartnotify_training_flow(
    dataset_path: Path = DEFAULT_DATASET,
    tracking_uri: str = DEFAULT_TRACKING_URI,
    promote: bool = True,
) -> dict:
    validation = task_validate_data(dataset_path)
    training = task_train_and_register(dataset_path, tracking_uri, promote)
    return {
        "orchestrator": "prefect" if _PREFECT_AVAILABLE else "local-fallback",
        "validation": validation,
        "training": training,
    }


@flow(name="smartnotify-monitoring-pipeline", validate_parameters=True)
def smartnotify_monitoring_flow(
    dataset_path: Path = DEFAULT_DATASET,
    sqlite_path: Path | None = None,
    simulate_drift: bool = True,
) -> dict:
    drift = task_monitor_drift(dataset_path, sqlite_path, simulate_drift)
    return {
        "orchestrator": "prefect" if _PREFECT_AVAILABLE else "local-fallback",
        "drift_report": drift,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "pipeline", choices=["train", "monitor"], default="train", nargs="?"
    )
    parser.add_argument("--simulate-drift", action="store_true")
    parser.add_argument("--tracking-uri", default=DEFAULT_TRACKING_URI)
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Démarre un déploiement Prefect 3 via flow.serve() (Ctrl+C pour arrêter).",
    )
    args = parser.parse_args()

    if args.serve and _PREFECT_AVAILABLE:
        smartnotify_monitoring_flow.serve(
            name="smartnotify-monitoring-deployment",
            interval=3600,
        )
        return 0

    if args.pipeline == "train":
        out = smartnotify_training_flow(tracking_uri=args.tracking_uri)
    else:
        out = smartnotify_monitoring_flow(simulate_drift=args.simulate_drift)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
