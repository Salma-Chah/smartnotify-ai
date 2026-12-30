#!/usr/bin/env bash
set -euo pipefail

# Pipeline complet : validation Pandera -> Train/Val/Test + MLflow -> Monitoring dérive
PYTHON_BIN="${PYTHON_BIN:-python3}"

echo "=== 1. Validation des données (Pandera) ==="
"$PYTHON_BIN" -X utf8 mlops/data_validation.py --output mlops/artifacts/data_validation.json

echo "=== 2. Entraînement Train/Val/Test + Baseline vs Modèle + MLflow Registry ==="
"$PYTHON_BIN" -X utf8 mlops/train_and_register.py

echo "=== 3. Simulation de dérive & évaluation différée (Evidently + PSI/TVD) ==="
"$PYTHON_BIN" -X utf8 mlops/drift_and_monitoring.py --simulate-drift

echo "=== 4. Orchestration Prefect ==="
"$PYTHON_BIN" -X utf8 mlops/prefect_flows.py monitor --simulate-drift

echo "[OK] Pipeline MLOps terminé. Artefacts dans mlops/artifacts/."
