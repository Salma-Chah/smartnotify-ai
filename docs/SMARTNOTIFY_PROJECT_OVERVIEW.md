# SmartNotify AI — Project Context, Architecture & Progress Report

**Repository:** https://github.com/Salma-Chah/smartnotify-ai  
**Live VPS (HTTPS 24/7):** https://smartnotify.duckdns.org  
**Last Updated:** 2026-12-30  

---

## 1. Project Context & Product Vision

**SmartNotify AI** is a personal, privacy-first, multi-channel AI notification copilot designed to eliminate notification fatigue across **Gmail, Telegram, WhatsApp Business, LinkedIn (via Gmail notifications), and iPhone captures** (PDFs, voice notes, screenshots).

Instead of another noisy inbox, SmartNotify AI acts as a calm command center (Desktop Web + iPhone PWA) that:
- **Triages priorities** automatically into `P1` (Urgent), `P2` (Follow-up), `P3` (Informational), and `À vérifier` (low confidence / missing content).
- **Extracts deadlines, meetings, and tasks** across all channels, explicitly flagging ambiguous dates (e.g. *"vendredi"*) for human confirmation.
- **Prepares editable AI reply drafts** in multiple tones, with a strict **Human-in-the-Loop** guarantee.
- **Delivers critical reminders 24/7**, even when the user's PC is turned off (via cloud-hosted VPS + Google Apps Script Gmail reminder sync).

### Core Design & Safety Pillars
1. **Absolute Human Control (Copilot, never Autopilot):** The AI can never autonomously send emails or messages. Every draft is editable and requires explicit human approval/copying.
2. **AI Transparency & Honesty:** Every priority displays concise rationale chips (e.g., `P1 · Échéance détectée`, `Contact VIP`). Uncertain or incomplete items route transparently to `À vérifier`.
3. **Privacy-by-Design Vault:** Message bodies, drafts, and personal metadata are encrypted at rest (Fernet AES-128-CBC + HMAC) in SQLite; authentication enforces Argon2id password hashing, TOTP MFA with single-use recovery codes, and strict per-user data isolation.
4. **Resource-Aware Engineering:** Runs comfortably on CPU-only environments (local Windows 8 GB RAM / Docker Desktop and Oracle Cloud VPS) without requiring a GPU.

---

## 2. System & Microservices Architecture

```mermaid
flowchart LR
    subgraph Sources["Channels & Inputs"]
        S1["Gmail (OAuth / Apps Script)"]
        S2["Telegram"]
        S3["WhatsApp Business"]
        S4["LinkedIn (via Gmail)"]
        S5["iPhone Captures (PDF / Audio / OCR)"]
    end

    subgraph Core["SmartNotify AI Core (Docker: smartnotify-ai)"]
        FE["smartnotify-frontend<br/>React 19 + TS + GSAP PWA + Caddy"]
        API["smartnotify-api<br/>FastAPI + Auth/MFA + /api/v1/ml/* + /metrics"]
        WRK["smartnotify-backend-worker<br/>Supervisor: Extraction, ML, Tasks, Reminders, Retention"]
        DB[("Encrypted SQLite<br/>Alembic 0001 -> 0011")]
    end

    subgraph MLOps["MLOps & Observability Microservices"]
        PROM["smartnotify-prometheus (:9090)"]
        GRAF["smartnotify-grafana (:3000)"]
        MLF["smartnotify-mlflow (:5000)<br/>Tracking & Model Registry"]
        PREF["smartnotify-prefect (:4200)<br/>Workflow Orchestration"]
        DVC["DVC + Pandera + Evidently + Feast"]
    end

    Sources --> API
    FE <--> API
    API <--> DB
    WRK <--> DB
    API -->|/metrics| PROM
    PROM --> GRAF
    DVC --> MLF
    PREF --> DVC
```

### Docker Compose Stack (`name: smartnotify-ai`)
Defined in `docker-compose.yml` (plus `docker-compose.prod.yml` for HTTPS via Caddy/Let's Encrypt):

| Container | Service | Local Port | Role |
|---|---|---|---|
| `smartnotify-frontend` | `proxy` | `127.0.0.1:8080` (`80/443` in prod) | Serves the React/TS PWA build and reverse-proxies `/api/*` to FastAPI |
| `smartnotify-api` | `api` | internal `8000` | FastAPI REST API, Auth/MFA, ML prediction API (`/api/v1/ml/*`), Prometheus `/metrics` |
| `smartnotify-backend-worker` | `worker` | internal | Runs `supervisor.py --all-users`: file extraction, classification, multichannel tasks, reminders, draft queue, retention |
| `smartnotify-prometheus` | `prometheus` | `127.0.0.1:9090` | Scrapes `/metrics` from `api:8000` every 15s |
| `smartnotify-grafana` | `grafana` | `127.0.0.1:3000` | Auto-provisioned dashboard *SmartNotify AI — Services & Qualité ML* |
| `smartnotify-mlflow` | `mlflow` | `127.0.0.1:5000` | Experiment Tracking & Model Registry (`champion` / `previous_champion`) |
| `smartnotify-prefect` | `prefect` | `127.0.0.1:4200` | Orchestration server UI for training and drift-monitoring flows |

### Infrastructure as Code (IaC) & Orchestration
- **Kubernetes (`infra/k8s/smartnotify-stack.yaml`):** Namespace, ConfigMap, PVC, Deployments & Services for all core + MLOps microservices with readiness/liveness probes and resource limits.
- **Local Cluster (`infra/kind/kind-config.yaml`):** `kind` cluster configuration with NodePort mappings (`8080`, `3000`, `5000`, `9090`).
- **Terraform (`infra/terraform/`):** Declarative provisioning of the Kubernetes namespace, ConfigMap, and PVC (`providers.tf`, `variables.tf`, `main.tf`, `outputs.tf`).

---

## 3. Backend, AI & MLOps Stack

### Backend & Security (`backend/`)
- **Framework:** FastAPI + SQLAlchemy 2.0 + Alembic migrations (`0001` through `0011`).
- **Security Controls:**
  - `enforce_production_guard()` wired across `main.py`, `serve_local.py`, and `supervisor.py`.
  - Argon2id password hashing, revocable sessions, TOTP MFA enforced at login with replay protection and single-use recovery codes.
  - `X-API-Key` header protection on `/api/v1/transcriptions` and `/api/v1/ml/*`.
  - Strict CORS, security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Cache-Control: no-store`), and automated retention worker (`enforce_retention()`).
- **Multimodal Extraction:** `faster-whisper` (audio transcription), `pypdf` (PDF text extraction), Pillow + OCR pipeline.

### AI & Full MLOps Pipeline (`mlops/`)
- **Data Validation (`mlops/data_validation.py`):** **Pandera** `DataFrameSchema` validating `classification_examples.tsv` (166 multilingual synthetic examples across French, English, Arabic, and Darija) and SQLite prediction logs.
- **Training, Baseline & Registry (`mlops/train_and_register.py`):**
  - Stratified 3-way **Train / Validation / Test** split (prevents evaluation leakage).
  - Explicit **Baseline** (`DummyClassifier(strategy="most_frequent")`) benchmarked against the **Candidate** (`TfidfVectorizer(words+char_wb) + LogisticRegression`).
  - Logged to **MLflow Tracking** and registered in **MLflow Model Registry** (`smartnotify-priority-classifier`) with explicit promotion (`champion` alias) and rollback (`previous_champion`).
- **SQLite Prediction Logging & Delayed Evaluation (`backend/app/ml_api.py`, migration `0011`):**
  - `POST /api/v1/ml/predict` persists every prediction, confidence, latency, and `model_version` in SQLite table `ml_prediction_logs`.
  - `POST /api/v1/ml/feedback` records delayed ground-truth labels (`actual_priority`) and updates real-time accuracy & P1 recall metrics (exposed to Prometheus/Grafana).
- **Drift Simulation & Quality Monitoring (`mlops/drift_and_monitoring.py`):**
  - Custom statistical checks (**PSI** on text length + **TVD** on source, language, and priority distributions).
  - **Evidently 0.7.23** interactive HTML drift report (`mlops/artifacts/evidently_drift_report.html`).
  - Realistic drift simulation (`--simulate-drift`) and delayed ground-truth evaluation.
- **Dataset & Pipeline Versioning (`dvc.yaml`, `params.yaml`, `.dvc/config`):** **DVC** reproducible 3-stage pipeline (`validate_data` → `train_and_register` → `monitor_drift`) with local remote storage (`.dvc_storage`).
- **Orchestration (`mlops/prefect_flows.py`):** **Prefect 3** `@flow` and `@task` pipelines (`smartnotify-training-pipeline`, `smartnotify-monitoring-pipeline`).
- **Feature Store (`mlops/feast/`):** Complementary **Feast** configuration (`feature_store.yaml`, `features.py`, `materialize_features.py` exporting `message_features.parquet`).
- **Environment Management:** `pyproject.toml` (**Poetry** groups: core, dev, mlops, feast), `venv`, and Bash scripts (`mlops/scripts/*.sh`).

---

## 4. Frontend & Mobile PWA (`frontend/`)

- **Stack:** React 19 + TypeScript (strict) + Vite 6 + Vitest + GSAP (`gsap`, `@gsap/react`).
- **Design System:**
  - **Light Mode (Default):** *Porcelain Blush & Calm Forest* (`#FAF7F8` canvas, `#FFFFFF` 1px-bordered cards, `#185841` Deep Forest primary, `#C97A92` / `#F9EEF2` Dusty Rose accents).
  - **Evening Dark Mode:** *Velvet Plum-Charcoal* (`#110E11` canvas, `#1A151A` cards, `#43B389` emerald, `#E29EB3` rose-gold).
  - **4 Hero Screens:** Tableau de bord (5-minute focus + 4 KPIs + source health), Boîte de réception intelligente (combined search + multi-filters before pagination + `Non lu`/`Traité` persistence + auto-refresh), Brouillons IA (split-view desktop / stacked iPhone + tone selector + prominent Copy + zero auto-send), Tâches & Rappels (unified multichannel list & calendar view + ambiguous-date confirmation + `.ics` export).
  - **Navigation & Overlays:** Slim desktop rail, `Ctrl/Cmd + K` Command Palette, 5-tab frosted iPhone bottom bar with safe-area insets and `≥ 44×44px` touch targets.
- **GSAP Motion Layer (`frontend/src/lib/motion.ts`):** GPU-composited (`transform`/`opacity` only), scoped lifecycle cleanup, and full `prefers-reduced-motion` support via `gsap.matchMedia()`.
- **PWA Security:** Offline app-shell caching with strict exclusion of `/api/*` private messages, tokens, and attachments.

---

## 5. What We Have Done So Far (Chronological Summary)

| Phase | Milestone | Key Outcomes & Evidence |
|---|---|---|
| **1. Core Build (Prompts 01–12)** | Full backend, connectors, multimodal extraction, ML classifier, cloud reminders, PWA frontend | Completed all 12 continuation prompts end-to-end |
| **2. Audit & Pre-Prod Consolidation** | Independent audit (`docs/AUDIT_COMPLET.md`: 71/100) → P0/P1 fixes (`docs/AUDIT_APRES_CORRECTIONS.md`: 83/100, Conditional GO) | Fixed Docker networking, `enforce_production_guard()`, TOTP MFA enforcement, retention worker, Gmail Web OAuth routes, multichannel tasks, VAPID/cloud sync transports, PWA offline shell & iOS icons |
| **3. Inbox & Unified Tasks/Reminders** | Closed remaining functional gaps vs. Cahier des Charges | Migration `0010` (`read_at`, `handled_at`), combined filters before pagination, auto-refresh preserving state, unified `/api/v1/tasks/unified`, List & Calendar views, zero duplicate reminders on reschedule |
| **4. 24/7 Cloud VPS Deployment** | Deployed SmartNotify AI to Oracle Cloud VPS (Casablanca, 1 OCPU / 12 GB RAM) | Live HTTPS via DuckDNS + Caddy Let's Encrypt (`https://smartnotify.duckdns.org`), user account created and verified |
| **5. UI/UX & GSAP Motion Redesign** | Elevated all 4 screens for Desktop + iPhone PWA | New design tokens (Light & Dark), centralized GSAP motion layer, `Ctrl+K` palette, verified 8/8 in live browser QA (`1280×800` & `390×844`, zero horizontal overflow, zero JS/GSAP errors) |
| **6. Full MLOps, Microservices & Infra** | Integrated every required MLOps & DevOps tool | Migration `0011` (`ml_prediction_logs`), API-key ML endpoints, Prometheus `/metrics`, Grafana auto-provisioned dashboard, Pandera, Train/Val/Test + Baseline vs Model + MLflow Registry/rollback, DVC (`dvc repro` + `dvc push`), Evidently HTML drift report, Prefect 3 live run, Feast Parquet, Poetry, K8s + kind + Terraform |
| **7. Local Docker Stack & GitHub CI/CD** | Launched 7-container stack in Docker Desktop & published to GitHub | `smartnotify-ai` stack running locally (all 7 containers Up); public repo `Salma-Chah/smartnotify-ai` live with **100% green GitHub Actions CI/CD** |

---

## 6. Verified Test & Quality Results

- **Backend Lint (Ruff):** `PASS` (`0` errors on `backend/` and `mlops/`)
- **Backend & MLOps Unit/Integration Tests (Pytest):** **112 passed** (migrations `0001`→`0011`, auth/MFA/security, connectors, classification, tasks/reminders, ML API + SQLite logs + Prometheus + Pandera + MLflow Registry/rollback + drift simulation + Prefect + Feast)
- **Cloud Apps Script Tests (Node.js):** **1/1 PASS** (`cloud/gmail_reminders/Code.test.cjs`)
- **Frontend Verification:** TypeScript strict `0` errors, Vitest **7/7 PASS**, Vite production build `PASS`, Live Browser QA **8/8 PASS**
- **Database Backup & Restore Test:** `PASS` (`version=0011`, `integrity=ok`, `foreign_keys=ok`)
- **GitHub Actions CI/CD:**
  - `smartnotify-ci` (`backend`, `frontend`, `mlops`, `cloud-node`): **100% PASS**
  - `whisper-unit-tests`: **PASS**

---

## 7. Optional Next Steps

1. **Sync Oracle VPS with Latest Build:** Pull the latest `main` branch onto the Oracle VPS and run `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build` to bring the redesigned UI + Prometheus/Grafana/MLflow/Prefect live at `https://smartnotify.duckdns.org`.
2. **Local Docker Login Account:** Create a local account inside the Docker Desktop `smartnotify-api` container if testing login on `http://127.0.0.1:8080`.
3. **Optional Live Kubernetes/Terraform Demo:** Execute `bash mlops/scripts/deploy_kind.sh` on the Linux VPS (12 GB RAM) if a live `kind` + `terraform` cluster demonstration is required.
