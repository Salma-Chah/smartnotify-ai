# Outils utilisés & Matrice de conformité MLOps — SmartNotify AI

Ce document établit la traçabilité complète entre la slide de référence **« Outils utilisés dans notre projet »** et l'implémentation réelle, testée et conforme aux documentations officielles (2026) dans le dépôt **SmartNotify AI**.

![Outils utilisés dans notre projet](./assets/outils-utilises.jpg)

---

## 1. Matrice de conformité des 15 outils du tableau

| # | Besoin du tableau | Outils retenus dans le projet | Statut | Fichiers / Preuves dans le repo | Commande de vérification | Conformité documentation officielle (2026) |
|---|---|---|---|---|---|---|
| 1 | Programmation et traitement | Python, Pandas, scikit-learn | **Vérifié** | `backend/app/classification.py`, `mlops/data_validation.py`, `mlops/train_and_register.py` | `python -X utf8 mlops/train_and_register.py` | Python 3.12, `pandas 2.3.3` (`<3` pour compatibilité Evidently), `scikit-learn 1.8.0` |
| 2 | Terminal et environnements | Bash, venv et instructions Poetry | **Vérifié** | `pyproject.toml`, `mlops/scripts/setup_env.sh`, `mlops/scripts/run_pipeline.sh`, `mlops/scripts/deploy_kind.sh` | `poetry check` et `bash mlops/scripts/setup_env.sh` | Format PEP 621 `[project]` + `[tool.poetry]` (`package-mode = false`) + groupes `[tool.poetry.group.*]` |
| 3 | Versionner le code | Git et configuration GitHub | **Vérifié** | `.gitignore`, `.gitattributes`, dépôt public `Salma-Chah/smartnotify-ai` | `git status` / `git remote -v` | Zéro secret, `.env`, `.local/` ni base SQLite privée versionnés |
| 4 | Tester le code et les données | pytest et Pandera | **Vérifié** | `mlops/data_validation.py`, `backend/tests/test_mlops_pipeline.py` (112 tests Pytest au total) | `python -X utf8 mlops/data_validation.py` et `pytest -q backend/tests` | Import officiel `import pandera.pandas as pa`, `lazy=True`, extra `pandera[pandas]` dans `pyproject.toml` |
| 5 | Suivre les expériences | MLflow Tracking | **Vérifié** | `mlops/train_and_register.py`, service `mlflow` dans `docker-compose.yml` | `python -X utf8 mlops/train_and_register.py` | Backend store SQLite (`sqlite:///`), log des paramètres, métriques val/test, `mlflow.sklearn.log_model(..., signature=infer_signature(...))` + `model_signature.json` |
| 6 | Organiser les versions des modèles | MLflow Model Registry | **Vérifié** | `mlops/train_and_register.py` (`promote_model`, `rollback_model`), `backend/app/ml_api.py` (`POST /api/v1/ml/reload`) | `python -X utf8 mlops/train_and_register.py --rollback` | Alias modernes `set_registered_model_alias` (`champion` / `previous_champion`), URI `models:/<name>@champion`. `smartnotify-api` tourne avec **1 seul worker Uvicorn** : `POST /api/v1/ml/reload` recharge immédiatement ce processus ; en mode multi-workers ou pour le conteneur `smartnotify-backend-worker`, effectuer `docker compose restart api worker` |
| 7 | Versionner les datasets et artefacts | DVC, avec stockage local pour le TP | **Vérifié** | `dvc.yaml`, `dvc.lock`, `params.yaml`, `.dvc/config` (remote `../.dvc_storage`) | `dvc status` / `dvc repro` / `dvc push` | Paramètres centralisés dans `params.yaml`, suivis par `dvc.yaml` et verrouillés dans `dvc.lock` |
| 8 | Exposer les prédictions | FastAPI | **Vérifié** | `backend/app/main.py`, `backend/app/ml_api.py` (`/api/v1/ml/predict`, `/feedback`, `/predictions`, `/reload`) | `pytest -q backend/tests/test_mlops_pipeline.py` | Sécurité `fastapi.security.APIKeyHeader` (visible dans OpenAPI `/docs`) + `secrets.compare_digest` |
| 9 | Conteneuriser | Docker et Docker Compose | **Vérifié** | `Dockerfile.backend`, `Dockerfile.frontend`, `docker-compose.yml`, `docker-compose.prod.yml` | `docker compose ps` | Stack unique `name: smartnotify-ai` (7 containers), ports admin/MLOps liés à `127.0.0.1`, limites RAM/CPU en prod |
| 10 | Automatiser CI/CD | GitHub Actions | **Vérifié** | `.github/workflows/ci.yml` (`backend`, `frontend`, `mlops`, `cloud-node`), `.github/workflows/whisper-unit-tests.yml` | `gh run list --limit 5` | 100 % vert sur `main` (Ruff, Pytest, Typecheck, Vitest, Build, Pandera, MLflow, Drift, Node) |
| 11 | Surveiller la qualité ML | Evidently et contrôles statistiques personnalisés | **Vérifié** | `mlops/drift_and_monitoring.py`, `mlops/artifacts/evidently_drift_report.html`, `mlops/artifacts/drift_report.json` | `python -X utf8 mlops/drift_and_monitoring.py --simulate-drift` | API pure Evidently 0.7 (`from evidently import DataDefinition, Dataset, Report`, `from evidently.presets import DataDriftPreset`, `text_columns=["text"]`, `include_tests=True`) + PSI/TVD |
| 12 | Surveiller les services | Prometheus et Grafana | **Vérifié** | `GET /metrics` (`backend/app/ml_api.py`), `deploy/monitoring/prometheus.yml`, `deploy/monitoring/grafana/dashboards/smartnotify-overview.json` | `curl http://127.0.0.1:8080/metrics` / Grafana `:3000` | Scrape 15s, métriques service (`http`, `rss_mb`, `queue_jobs`) + qualité ML (`predictions_total`, `latency`, `labeled_accuracy`), dashboard auto-provisionné |
| 13 | Orchestrer les traitements | Prefect | **Vérifié** | `mlops/prefect_flows.py`, service `prefect` (`:4200`) dans `docker-compose.yml` | `python -X utf8 mlops/prefect_flows.py monitor --simulate-drift` | API pure Prefect 3 (`@flow(validate_parameters=True)`, `@task`, `--serve` via `flow.serve()`) |
| 14 | Gérer l'infrastructure | Kubernetes et Terraform, avec kind pour le laboratoire local | **Configuré** (`kind`/`terraform` CLI non installés sur ce PC Windows) | `infra/kind/kind-config.yaml`, `infra/k8s/smartnotify-stack.yaml`, `infra/terraform/{providers,variables,main,outputs}.tf`, `mlops/scripts/deploy_kind.sh` | `bash mlops/scripts/deploy_kind.sh` (sur hôte Linux/VPS) | `kind.x-k8s.io/v1alpha4`, ressources Terraform `_v1` (`kubernetes_namespace_v1`, `kubernetes_config_map_v1`, `kubernetes_persistent_volume_claim_v1`) |
| 15 | Partager les caractéristiques ML | Feast, dans un parcours complémentaire | **Parquet vérifié** (`feast` CLI optionnel non installé) | `mlops/feast/feature_store.yaml`, `mlops/feast/features.py`, `mlops/feast/materialize_features.py` | `python -X utf8 mlops/feast/materialize_features.py` puis `cd mlops/feast && feast apply` | `entity_key_serialization_version: 3`, `provider: local`, online store SQLite + `FileSource` Parquet |

---

## 2. Vérification des 6 exigences du bloc vert

| Exigence obligatoire | Implémentation exacte | Test automatisé qui le prouve | Commande de démonstration |
|---|---|---|---|
| **1. SQLite pour enregistrer les prédictions et la version du modèle utilisée** | Table `ml_prediction_logs` (migration Alembic `0011_ml_prediction_logs.py`, modèle `MlPredictionLog` dans `backend/app/models.py`, écriture dans `POST /api/v1/ml/predict` de `backend/app/ml_api.py`) | `test_ml_predict_api_key_sqlite_logging_feedback_and_prometheus` | `pytest -q backend/tests/test_mlops_pipeline.py -k predict` |
| **2. Une clé API pour protéger l'accès aux prédictions** | `APIKeyHeader(name="X-API-Key")` + `secrets.compare_digest` dans `backend/app/ml_api.py` (`_require_ml_api_key`) et `backend/app/main.py` (`require_api_key`) ; retourne `401` si absente ou invalide | `test_ml_predict_api_key_sqlite_logging_feedback_and_prometheus` | `curl -i -X POST http://127.0.0.1:8080/api/v1/ml/predict` (doit renvoyer `401`) |
| **3. Un modèle de référence simple (baseline) pour vérifier l'intérêt du modèle entraîné** | `DummyClassifier(strategy="most_frequent")` comparé au pipeline `TfidfVectorizer(words+char_wb) + LogisticRegression` dans `mlops/train_and_register.py` (`beats_baseline_on_val`) | `test_pandera_validation_and_mlflow_train_promote_rollback` | `python -X utf8 mlops/train_and_register.py` |
| **4. Séparation entraînement / validation / test pour éviter une évaluation trompeuse** | Split stratifié 3 voies (`train` 60 % / `validation` 20 % / `test` 20 %, soit 99 / 33 / 34 lignes) dans `prepare_splits()` (`mlops/train_and_register.py`) | `test_pandera_validation_and_mlflow_train_promote_rollback` | Voir `splits` dans `mlops/artifacts/training_metrics.json` |
| **5. Promotion explicite du modèle et retour à une version précédente (rollback)** | `promote_model()` (`champion` / `previous_champion`) et `rollback_model()` dans `mlops/train_and_register.py` + hot-reload FastAPI via `POST /api/v1/ml/reload` | `test_pandera_validation_and_mlflow_train_promote_rollback` | `python -X utf8 mlops/train_and_register.py --rollback` |
| **6. Simulation de dérive et évaluation dès que les véritables réponses deviennent disponibles** | `simulate_drifted_batch()` + `evaluate_delayed_ground_truth()` + PSI/TVD + rapport Evidently (`mlops/drift_and_monitoring.py`) et endpoint `POST /api/v1/ml/feedback` (`backend/app/ml_api.py`) | `test_drift_simulation_prefect_flow_and_feast_features` et `test_ml_predict_api_key_sqlite_logging_feedback_and_prometheus` | `python -X utf8 mlops/drift_and_monitoring.py --simulate-drift` |

---

## 3. Guide de démo & preuves pour le rapport et la soutenance

### Lancer la stack Docker complète (branche unique `smartnotify-ai`)
```bash
docker compose up -d --build
docker compose ps
```

### URLs locales à capturer pour le rapport / la démo
- **SmartNotify AI (Frontend PWA + API)** : `http://127.0.0.1:8080`
- **Grafana (Dashboard Services & Qualité ML)** : `http://127.0.0.1:3000` (`admin` / `smartnotify-admin`)
- **MLflow (Tracking & Model Registry)** : `http://127.0.0.1:5000`
- **Prometheus (Targets & métriques `/metrics`)** : `http://127.0.0.1:9090`
- **Prefect Server UI (Flows & Runs)** : `http://127.0.0.1:4200`
- **Rapport Evidently HTML** : ouvrir `mlops/artifacts/evidently_drift_report.html` dans Chrome

### Commandes de preuve reproductibles
```bash
# 1. Validation Pandera + Pipeline DVC (3 étapes) + stockage local
dvc repro && dvc status && dvc push

# 2. Orchestration Prefect 3
python -X utf8 mlops/prefect_flows.py monitor --simulate-drift

# 3. Promotion / Rollback MLflow Model Registry
python -X utf8 mlops/train_and_register.py --rollback

# 4. Vérification Poetry & suite complète de tests
poetry check
ruff check backend/app backend/migrations backend/scripts backend/tests mlops
pytest -q backend/tests
```
