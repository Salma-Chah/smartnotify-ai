# SmartNotify AI — Baseline de reprise (Prompt 01)

**Date de vérification :** 21 décembre 2026  
**Machine de référence :** Windows (7,41 Go RAM utilisables / 8 Go nominaux, CPU sans GPU, ~6,1 Go libres sur `C:`)  
**Dépôt :** Workspace extrait d'archive ZIP (pas de dossier `.git` initialisé ; `.gitignore`, `.gitattributes` et `.github/workflows/whisper-unit-tests.yml` présents).

---

## 1. Inventaire de l'environnement et classification des fichiers

### Outils et versions vérifiés
| Composant | Version / état | Remarque |
|---|---|---|
| Python (système & `backend/.venv`) | `3.12.10` (Python 3.13 aussi présent sur la machine) | `backend/.venv` réutilisé sans duplication |
| FastAPI / Uvicorn | `0.168.0` / `0.56.0` | API locale sur `127.0.0.1` |
| SQLAlchemy / Alembic | `2.0.59` / `1.20.1` | Migrations `0001` à `0007` (22 tables) |
| Cryptography / Argon2-cffi | `51.0.1` / `25.1.0` | Chiffrement Fernet/MultiFernet + Argon2id |
| Scikit-learn | `1.8.0` | Classifieur local TF-IDF + Logistic Regression |
| faster-whisper / PyAV / CTranslate2 | `1.2.1` / `18.1.1` / `4.9.3` | Contrainte `av>=11,<19` respectée (compatibilité issue #1589) |
| Pytest / Ruff | `9.2.0` / `0.17.7` | Suite backend + lint |
| Node.js | `v22.20.0` | Exécute `cloud/gmail_reminders/Code.test.cjs` |
| Docker | `29.2.1` (facultatif) | Non requis pour le dev local 8 Go RAM |
| Ollama | CLI `0.40.14` (daemon arrêté lors du contrôle) | Modèle `qwen2.5` présent dans `%USERPROFILE%\.ollama\models` |
| Modèles HuggingFace en cache | `faster-whisper-tiny`, `base`, `small`, `Qwen2.5-1.5B-Instruct` | Présents dans `%USERPROFILE%\.cache\huggingface\hub` (non dupliqués) |
| Tesseract OCR / PyMuPDF | **Absents** | Non installés dans l'environnement ni dans `requirements.txt` |

### Distinction sources / dépendances / artefacts / données privées
- **Sources versionnables :** `backend/app/`, `backend/migrations/`, `backend/scripts/`, `backend/tests/`, `backend/alembic.ini`, `backend/requirements*.txt`, `backend/.env.example`, `cloud/gmail_reminders/`, `cloud/gmail_sync/`, `.github/workflows/`, `docs/` (hors `docs/LOCAL_RUN_STATUS.md`), `installer_windows.py`, lanceurs `*.cmd`, `.gitignore`, `.gitattributes`, `README.md`.
- **Dépendances (exclues) :** `backend/.venv/` (et futur `frontend/node_modules/`).
- **Caches et artefacts générés (exclus) :** `__pycache__/`, `.pytest_cache/`, `.ruff_cache/`, `docs/LOCAL_RUN_STATUS.md`.
- **Données privées / locales (strictement exclues, non lues, non copiées) :** `.local/` (contient `smartnotify.sqlite3`, sauvegardes `smartnotify-before-*.sqlite3*`, `gmail-smartnotify-desktop.json`, journaux `*.log`, fichiers audio de démonstration `*.wav`, sous-dossiers `gmail-reminders-cloud` et `gmail-sync-cloud`).
- **Audit secrets :** scan automatisé de **124 fichiers source/texte** (hors `.local/`, `.venv/`, caches et binaires) : **0 motif de secret exposé** dans les sources. Les données privées et le fichier OAuth de bureau restent confinés dans `.local/` (couvert par `.gitignore`, renforcé pour `.env.*`, `*client_secret*.json`, `*credentials*.json`, `*oauth*.json`, `*.log`, `*.dpapi`, `*.key`, `node_modules/`, builds et caches). Aucune révocation immédiate n'est requise sur les sources versionnables ; ne jamais copier `.local/` dans un dépôt Git ou une archive partagée.

---

## 2. Évolution documentée de la règle d'envoi (PDF historique vs code actuel)

| Période / Source | Règle d'envoi | Détails |
|---|---|---|
| **PDF historique (22 nov. 2026)** — `docs/cadrage/SmartNotify_AI_Architecture_et_Cahier_des_Charges_CORRIGE.pdf` (sections 1.3, FR-18, NFR-04, 11.1) | **Non-envoi absolu par conception** | Aucune route d'envoi, aucune permission d'écriture (`gmail.send` interdit) ; bouton uniquement « Copier le brouillon ». |
| **Prompts 1–7 (`docs/cadrage/SmartNotify_AI_Prompts/`), `docs/PROJECT_CONTEXT.md` et code actuel (`backend/app/gmail_delivery.py`, `history_api.py`, migration `0005`)** | **Envoi Gmail contrôlé après confirmation humaine explicite** | L'IA génère uniquement des brouillons modifiables et **ne peut jamais envoyer seule**. L'envoi Gmail exige : (1) un consentement OAuth `gmail.send` séparé de `gmail.readonly`, (2) une validation préalable de la version exacte du brouillon (`POST /api/v1/drafts/{id}/approve`, révoquée si réédition), (3) une confirmation explicite du destinataire et du compte (`POST /api/v1/drafts/{id}/send`), avec clé d'idempotence et gestion de l'état `unknown` sans renvoi automatique aveugle. |
| **Autres canaux (Telegram, WhatsApp Business, LinkedIn)** | **Aucun envoi implémenté** | Copie locale du brouillon uniquement tant qu'un envoi sûr et officiellement permis n'est pas démontré. LinkedIn personnel : pas d'envoi DM direct. |
| **Rappels personnels Gmail** (`gmail_mobile_reminders.py`, `cloud/gmail_reminders/`) | **Distincts des réponses** | Envoi d'alertes personnelles à l'adresse du compte propriétaire uniquement, avec option de pause et statut persistant. |

**Décision conservée :** l'envoi automatique reste strictement interdit ; l'évolution vers l'envoi Gmail confirmé humainement est actée et documentée sans réactiver aucun automatisme d'envoi de réponse.

---

## 3. Matrice des exigences (`docs/cadrage` vs existant)

Légende statut : `IMPLÉMENTÉ (RÉEL)`, `IMPLÉMENTÉ (SIMULÉ)`, `PARTIEL`, `MANQUANT`, `ÉVOLUÉ`.

### 3.1 Exigences fonctionnelles (FR-01 à FR-23 + Prompts 1–7)

| ID | Exigence (`docs/cadrage`) | Statut actuel | Preuves (fichiers / tests) | Manque / écart | Risque | Priorité |
|---|---|---|---|---|---|---|
| **FR-01** | Connecter Gmail en lecture seule (`gmail.readonly`, PKCE, `state`, curseur) | **IMPLÉMENTÉ (RÉEL)** | `backend/app/gmail.py`, `gmail_oauth.py`, `gmail_sync.py`, `gmail_history.py`, `tests/test_gmail.py` | Activation OAuth manuelle locale ; pas d'UI React de connexion | Moyen (expiration jeton / UX CLI) | P2 |
| **FR-02** | Importer texte, PDF, image ou audio via dashboard ou partage iPhone (Raccourci iOS) | **PARTIEL** | `POST /api/v1/messages`, `POST /api/v1/transcriptions` (`history_api.py`, `main.py`, `tests/test_api.py`, `test_history.py`) | Pas de route `/api/v1/ingest/share` dédiée, pas d'upload PDF/image, pas de guide/dossier `ios-shortcuts/` | Élevé (parcours iPhone volontaire incomplet) | P1 |
| **FR-03** | Déduplication robuste par `(source_id, remote_id)` et idempotence | **IMPLÉMENTÉ (RÉEL)** | `backend/app/models.py`, `history.py`, `tests/test_history.py`, `test_gmail.py`, `test_whatsapp.py`, `test_telegram_history.py` | Empreinte secondaire pour imports sans `remote_id` à vérifier lors d'ajout d'import iPhone | Faible | P3 |
| **FR-04** | Afficher source, expéditeur, horodatage, type, aperçu, état du traitement | **PARTIEL** | API `GET /api/v1/messages` et `/{id}` (`history_api.py`, `history_schemas.py`, `tests/test_history.py`) | Pas de frontend React/PWA Smart Inbox (seules `/brouillons` et `/rappels` HTML existent) | Élevé (UX cible mobile absente) | P1 |
| **FR-05** | Filtrer par source, priorité, échéance, non-lu et « À vérifier » | **PARTIEL** | Filtres `source_id`, `priority` (`P1`/`P2`/`P3`/`review`), `kind`, `content_state` (`history_api.py`) | Pas de filtre `unread` ni filtre par échéance sur `/api/v1/messages` | Moyen | P2 |
| **FR-06** | Rechercher dans les métadonnées et textes extraits autorisés | **MANQUANT** | — | Contenus chiffrés en base : pas de recherche plein texte ni filtrage serveur exposé | Moyen (contrainte chiffrement/indexation) | P2 |
| **FR-07** | Importer contenus Telegram accessibles | **PARTIEL** | Bot dédié privé avec `/lier`, `/delier` (`telegram.py`, `telegram_history.py`, `tests/test_telegram.py`, `test_telegram_history.py`) | Bot dédié vocaux uniquement (pas de client utilisateur TDLib multi-chats) | Faible (hors priorité immédiate, conforme périmètre bot dédié) | P3 |
| **WA / LN** | Connecteurs WhatsApp Business Cloud API et LinkedIn via Gmail | **IMPLÉMENTÉ (SIMULÉ / RÉEL PARTIEL)** | `whatsapp.py`, `whatsapp_api.py`, `linkedin.py`, `tests/test_whatsapp.py`, `test_gmail.py` | WhatsApp réel bloqué par compte Meta + URL HTTPS publique ; LinkedIn DM sans texte correctement signalé `missing`/`partial` | Moyen (dépendance externe Meta) | P2 |
| **FR-08** | Extraction texte PDF natif (PyMuPDF) et OCR images/PDF scannés (Tesseract) | **MANQUANT** | — | Ni PyMuPDF ni Tesseract ni pipeline d'extraction PDF/image implémentés | Élevé (multimodal incomplet) | P2 |
| **FR-09** | Transcrire audios accessibles (`faster-whisper` CPU INT8) et signaler incertitude | **IMPLÉMENTÉ (RÉEL)** | `transcription.py`, `audio_validation.py`, `tests/test_transcription.py`, `test_audio_validation.py` | Évaluation qualité darija et corpus humain réel à compléter | Faible | P3 |
| **FR-10** | Classer P1/P2/P3 avec scores, règles et justification courte | **IMPLÉMENTÉ (RÉEL)** | `classification.py`, `classification_worker.py`, `classification_examples.tsv`, `tests/test_classification.py` | Évaluation sur messages réels étiquetés par l'utilisateur à mener | Moyen | P2 |
| **FR-11** | Router cas incertains/incomplets vers « À vérifier » (`review`) | **IMPLÉMENTÉ (RÉEL)** | `classification.py`, `tests/test_classification.py` | Couvre confiance insuffisante et contenu partiel/manquant | Faible | P3 |
| **FR-12** | Correction manuelle de priorité et enregistrement du feedback | **IMPLÉMENTÉ (RÉEL)** | `PATCH /api/v1/messages/{id}/priority`, `POST /api/v1/feedback` (`history_api.py`, `tests/test_history.py`, `test_classification.py`) | Pas d'écran UI dédié au feedback/historique des corrections | Moyen | P2 |
| **FR-13** | Préférences par source, contact/entreprise VIP, type et mots-clés | **PARTIEL** | Tables `preferences`, `vip_contacts`, `vip_companies` (`models.py`, `classification.py`, `linkedin.py`) | Pas de routes CRUD API pour gérer VIP/préférences depuis l'UI | Moyen | P2 |
| **FR-14** | Réentraînement incrémental contrôlé sur corrections validées (rollback) | **MANQUANT** | — | Pas de pipeline de réentraînement sur la table `feedback` ni comparaison avant/après | Moyen | P3 |
| **FR-15** | Utiliser le contexte de conversation uniquement si disponible | **PARTIEL** | `thread_id` stocké (`models.py`), `gmail_drafts.py` utilise le mail source | Pas d'agrégation multi-messages d'un fil pour classification/brouillon | Faible | P3 |
| **FR-16** | Générer un brouillon dans la langue et le ton adaptés (Qwen2.5 1.5B via Ollama) | **IMPLÉMENTÉ (RÉEL)** | `gmail_drafts.py`, `model_slot.py`, `tests/test_gmail_drafts.py` | Limité à Gmail ; pas de sélection interactive langue/ton ni régénération depuis l'UI | Moyen | P2 |
| **FR-17** | Lire / modifier / régénérer / copier le brouillon | **PARTIEL** | `draft_review.html` (`/brouillons`), `GET/PATCH /api/v1/drafts/{id}`, `approve`, `reopen` (`tests/test_gmail_drafts.py`) | Régénération à la demande et bouton dédié « Copier » (notamment hors Gmail) à compléter dans l'UI PWA | Moyen | P1 |
| **FR-18** | Historique : aucune fonction d'envoi → **ÉVOLUÉ** : envoi Gmail après confirmation humaine explicite uniquement | **ÉVOLUÉ (IMPLÉMENTÉ RÉEL)** | `gmail_delivery.py`, `history_api.py`, `draft_review.html`, migration `0005`, `tests/test_gmail_drafts.py` | Envoi autonome toujours absent ; confirmation version/destinataire/compte + `gmail.send` séparé en place ; autres canaux sans envoi | Critique (à préserver par tests de non-régression) | P1 |
| **FR-19** | Détecter tâches, rendez-vous, réunions, devoirs, échéances | **IMPLÉMENTÉ (RÉEL)** | `gmail_reminders.py`, `reminder_dates.py`, `tests/test_gmail_reminders.py` | Ciblé sur Gmail ; extension aux autres sources (Telegram, imports) à faire | Moyen | P2 |
| **FR-20** | Demander confirmation des dates ambiguës avant planification | **IMPLÉMENTÉ (RÉEL)** | `gmail_reminders.py`, `reminder_review.html`, `PATCH /api/v1/gmail-reminders/{id}`, `tests/test_gmail_reminders.py` | Fonctionnel sur `/rappels` ; à intégrer dans la future PWA | Faible | P2 |
| **FR-21** | Alerte PWA / Web Push et rappels téléphone | **PARTIEL** | Notifications navigateur locales (`/rappels`), envoi mail mobile (`gmail_mobile_reminders.py`, `tests/test_gmail_mobile_reminders.py`), Apps Script (`cloud/gmail_reminders/`, `Code.test.cjs`) | Pas de PWA / Service Worker / Web Push ; sync bidirectionnelle modifications/annulations PC ↔ Apps Script encore ouverte (cf. `PROJECT_CONTEXT.md`) | Élevé (risque rappel obsolète ou doublon PC éteint) | P1 |
| **FR-22** | Export `.ics` pour les échéances confirmées | **MANQUANT** | — | Aucun générateur/endpoint `.ics` | Faible | P2 |
| **FR-23** | Désactiver les alertes par catégorie et par source | **PARTIEL** | Pause globale des rappels mobiles (`PATCH /api/v1/gmail-reminders/mobile`) | Pas de granularité par catégorie/source | Moyen | P2 |

### 3.2 Exigences non fonctionnelles, UI, Sécurité, MLOps/DevOps

| ID / Domaine | Exigence | Statut actuel | Preuves | Manque / écart | Risque | Priorité |
|---|---|---|---|---|---|---|
| **NFR-01 / NFR-03** | Windows 8 Go RAM sans GPU ; un seul job IA lourd à la fois | **IMPLÉMENTÉ (RÉEL)** | `model_slot.py`, `transcription.py` (INT8, 429 si occupé), `jobs.py` | Pas de garde-fou `psutil` RAM/CPU ni benchmark automatisé pic RAM | Moyen (machine à 91% RAM / 6,1 Go disque libre) | P2 |
| **NFR-02** | Dashboard sans charger de modèle IA lourd | **IMPLÉMENTÉ (RÉEL)** | `main.py`, `serve_local.py` (Whisper chargé à la demande) | OK | Faible | P3 |
| **NFR-05** | Import idempotent, jobs reprenables, erreurs visibles | **IMPLÉMENTÉ (RÉEL)** | `jobs.py`, `history.py`, `tests/test_history.py`, `test_telegram_history.py` | Observabilité UI du dernier passage / erreurs à enrichir | Moyen | P2 |
| **NFR-06 / UI** | Frontend React + TypeScript strict + Vite + Tailwind + shadcn/ui + PWA mobile | **MANQUANT** | Seules 2 pages HTML statiques locales (`/brouillons`, `/rappels`) existent | Aucun dossier `frontend/` dans le projet | Élevé (cible produit mobile) | P1 |
| **NFR-07 / Sécurité** | Auth, chiffrement au repos, sauvegarde/restauration, rétention/purge | **PARTIEL** | Argon2id, sessions révocables, Fernet/MultiFernet, `manage_data.py backup/rotate-keys/purge-audit`, CSP stricte | Pas d'endpoint `DELETE /api/v1/user-data`, pas de politique de rétention par compte, pas de TLS/CORS production/MFA | Élevé avant hébergement public | P1 |
| **MLOps / DevOps** | CI/CD, Docker, observabilité, évaluation ML reproductible | **PARTIEL** | `.github/workflows/whisper-unit-tests.yml` (pytest backend uniquement) | Pas de Ruff/Node/frontend en CI, pas de Dockerfile/Compose minimal, pas de rapport ML systématique ni DVC/MLflow | Moyen | P3 |
| **Hébergement indépendant du PC** | Backend hébergé + PWA mobile autonome | **MANQUANT** | Prototype 100% local `127.0.0.1` + Apps Script partiel | Architecture déploiement (HTTPS, DB persistante, workers, secrets manager) à préparer | Élevé (objectif final) | P2 |

---

## 4. Ordre de traitement recommandé pour la suite

1. **Sécuriser le point de départ (ce Prompt 01) :** environnement reproductible, `.gitignore` durci, 77 tests backend + Ruff + tests Node au vert, sauvegarde/restauration isolée vérifiée, API démo validée.
2. **Fiabiliser la synchronisation des rappels cloud (PC éteint) & l'observabilité :** résoudre la propagation des modifications/annulations locales vers Apps Script et exposer l'état des traitements/erreurs.
3. **Construire le frontend React/TypeScript PWA mobile :** Dashboard, Smart Inbox (filtres/recherche), Message Detail, AI Drafts (édition/copie/confirmation Gmail), Tasks & Reminders (confirmation/export `.ics`), Sources & Settings.
4. **Compléter les API manquantes & parcours iPhone :** CRUD VIP/préférences, filtre/recherche, endpoint d'import/partage iPhone + documentation `ios-shortcuts/`, purge `DELETE /api/v1/user-data`.
5. **Multimodal & IA :** extraction PDF (PyMuPDF), OCR (Tesseract optionnel), garde-fou `psutil`, réentraînement contrôlé sur feedback et évaluation multilingue (FR/EN/AR/darija).
6. **Durcissement sécurité, CI/CD & hébergement :** CI complète (backend + Ruff + Node + frontend), Docker Compose minimal, stratégie HTTPS/secrets/rétention avant toute exposition distante.
