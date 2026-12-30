# Guide MLOps, Microservices & Infrastructure — SmartNotify AI

Ce guide couvre l'ensemble des outils MLOps et microservices intégrés dans SmartNotify AI.

## 1. Environnement : Bash, venv et Poetry

- **Poetry** (configuré dans `pyproject.toml`) :
  ```bash
  poetry install --with dev,mlops --no-root
  poetry run pytest -q backend/tests
  ```
- **venv + pip** (Windows ou Linux) :
  ```bash
  bash mlops/scripts/setup_env.sh
  ```

## 2. API de prédiction protégée par clé API + SQLite + Prometheus

- **Endpoint prédiction** : `POST /api/v1/ml/predict` (en-tête obligatoire `X-API-Key: <SMARTNOTIFY_API_KEY>`).
  Chaque appel enregistre la prédiction, la confiance, la latence et la **version du modèle** dans la table SQLite `ml_prediction_logs` (migration Alembic `0011`).
- **Vérité terrain différée** : `POST /api/v1/ml/feedback` enregistre `actual_priority` dans SQLite dès que la vraie réponse est connue et met à jour l'accuracy réelle.
- **Consultation & métriques SQLite** : `GET /api/v1/ml/predictions`.
- **Métriques Prometheus** : `GET /metrics` (débit HTTP, latence ML p95, compteurs P1/P2/P3/review, accuracy sur vérité terrain, mémoire RSS, profondeur de file).

## 3. Validation des données (Pandera), Train/Val/Test, Baseline vs Modèle & MLflow

```bash
# Validation Pandera
python -X utf8 mlops/data_validation.py

# Entraînement stratifié Train / Validation / Test + Baseline (DummyClassifier) vs TF-IDF+LogReg
# + MLflow Tracking + MLflow Model Registry + promotion explicite (alias 'champion')
python -X utf8 mlops/train_and_register.py

# Rollback explicite vers 'previous_champion'
python -X utf8 mlops/train_and_register.py --rollback
```

## 4. DVC (versionnement datasets & artefacts avec stockage local TP)

Le pipeline reproductible est défini dans `dvc.yaml`, `params.yaml` et `.dvc/config` (remote local `../.dvc_storage`) :

```bash
dvc repro
dvc push
```

## 5. Surveillance qualité ML (Evidently + PSI/TVD), simulation de dérive & Prefect

```bash
# Simulation de dérive + contrôles statistiques (PSI, TVD) + évaluation sur vérité terrain différée + rapport Evidently
python -X utf8 mlops/drift_and_monitoring.py --simulate-drift

# Orchestration Prefect (flows train / monitor)
python -X utf8 mlops/prefect_flows.py train
python -X utf8 mlops/prefect_flows.py monitor --simulate-drift
```

## 6. Microservices Docker Compose (Prometheus, Grafana, MLflow)

Les services cœur (`api`, `worker`, `proxy`) restent légers par défaut. Les microservices MLOps et Monitoring s'activent à la demande par profils :

```bash
# Cœur + Prometheus (:9090) + Grafana (:3000, dashboard auto-provisionné)
docker compose --profile monitoring up -d

# Cœur + MLflow Tracking & Model Registry (:5000)
docker compose --profile mlops up -d

# Stack complète
docker compose --profile monitoring --profile mlops up -d
```

- **Grafana** : `http://127.0.0.1:3000` (dashboard *SmartNotify AI — Services & Qualité ML* pré-chargé depuis `deploy/monitoring/grafana/dashboards/smartnotify-overview.json`).
- **Prometheus** : `http://127.0.0.1:9090` (scrape `api:8000/metrics`).
- **MLflow UI** : `http://127.0.0.1:5000`.

## 7. Infrastructure : Kubernetes, kind & Terraform

- Configuration cluster local **kind** : `infra/kind/kind-config.yaml`
- Manifestes **Kubernetes** (`api`, `worker`, `proxy`, `mlflow`, `prometheus`, `grafana`) : `infra/k8s/smartnotify-stack.yaml`
- Infrastructure as Code **Terraform** : `infra/terraform/` (`providers.tf`, `variables.tf`, `main.tf`, `outputs.tf`)
- Script de déploiement local :
  ```bash
  bash mlops/scripts/deploy_kind.sh
  ```

## 8. Feature Store Feast (parcours complémentaire)

- Configuration : `mlops/feast/feature_store.yaml` et `mlops/feast/features.py`
- Génération des features offline :
  ```bash
  python -X utf8 mlops/feast/materialize_features.py
  # Puis si Feast est installé :
  # cd mlops/feast && feast apply
  ```
