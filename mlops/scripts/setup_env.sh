#!/usr/bin/env bash
set -euo pipefail

# Préparation environnement Python (venv ou Poetry) pour SmartNotify AI
if command -v poetry >/dev/null 2>&1; then
  echo "[Poetry] Installation des dépendances cœur + dev + mlops..."
  poetry install --with dev,mlops --no-root
else
  echo "[venv] Création et installation dans backend/.venv..."
  python3 -m venv backend/.venv
  source backend/.venv/bin/activate
  pip install --upgrade pip
  pip install -r backend/requirements-dev.txt -r mlops/requirements-mlops.txt
fi
echo "[OK] Environnement prêt."
