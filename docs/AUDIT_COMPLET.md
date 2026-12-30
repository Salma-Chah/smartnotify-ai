# Audit complet et indépendant — SmartNotify AI

**Date de l’audit :** 21 décembre 2026  
**Périmètre audité :** Dépôt local complet (`backend/`, `frontend/`, `cloud/`, `deploy/`, `docs/`, `ios-shortcuts/`, `.github/workflows/`, `Dockerfile.*`, `docker-compose.yml`, scripts Windows) — **sans modification du code source, sans lecture ni altération de `.local/`**.  
**Rôles mobilisés :** Architecte logiciel senior, Ingénieur IA/ML, Expert cybersécurité, Ingénieur DevOps, Ingénieur QA.

---

## 1. Résumé exécutif

SmartNotify AI présente une **base backend solide, bien testée localement et sérieusement conçue sur le plan de la sécurité des données au repos** (chiffrement Fernet/MultiFernet + DPAPI Windows, Argon2id, isolation propriétaire multi-colonnes `owned_reference`, migrations Alembic `0001→0009` vérifiées aller-retour, non-envoi autonome par l’IA strictement respecté).

En revanche, l’audit indépendant révèle un **écart net entre ce qui existe comme modules unitaires testés et ce qui est réellement branché en bout-en-bout pour une utilisation déployée 24/7** :

- **1 anomalie Critique (DevOps / Docker)** : `Dockerfile.backend` lance `scripts/serve_local.py` qui lie Uvicorn en dur sur `127.0.0.1` (`backend/scripts/serve_local.py:36`), rendant l’API totalement injoignable depuis le conteneur reverse proxy Caddy (`api:8000`) dans `docker-compose.yml` (`502 Bad Gateway` garanti).
- **6 anomalies Élevées (Sécurité, IA, Cloud, Web Push, OAuth Web)** :
  1. `enforce_production_guard()` (`backend/app/security_hardening.py:48`) n’est **jamais appelé** au démarrage de l’application (`main.py` / `serve_local.py`).
  2. Le **MFA TOTP** (`POST /auth/mfa/verify`) n’est **jamais vérifié lors de `POST /api/v1/auth/login`** (`backend/app/history_auth.py:101-125`).
  3. La **politique de rétention** (`privacy.retention`) est enregistrée en préférence mais **aucun worker ne purge les données expirées**.
  4. **`GmailWebOAuthService`** (`backend/app/gmail_oauth.py:113`) et **`extract_tasks_for_message`** (`backend/app/assistant_service.py:314`) sont implémentés et testés unitairement mais **non branchés** (aucune route HTTP OAuth web, aucun appel dans `supervisor.py` pour les tâches hors Gmail).
  5. Les transports **Web Push** (`backend/app/web_push.py:39`) et **Cloud Sync Apps Script** (`backend/app/gmail_reminder_sync.py:593`) ne disposent que d’implémentations **simulées** (`SimulatedPushTransport`, `SimulatedCloudTransport`) — aucun transport réseau VAPID/RFC 8291 ni canal HTTP cloud live n’est implémenté.
  6. Le **Service Worker PWA** (`frontend/public/sw.js:5-6`) ne met pas en cache les bundles Vite (`/assets/*.js`, `/assets/*.css`), provoquant un échec d’affichage hors ligne, et le frontend React n’expose pas encore plusieurs écrans critiques pourtant présents côté API (confirmation/annulation de rappels, génération/régénération de brouillons, VIP, MFA, Push, purge RGPD).

### Notation globale par domaine (/100)

| Domaine | Note /100 | Justification synthétique (critères explicites) |
|---|---:|---|
| **Architecture & Backend** | **78 / 100** | Modèle SQLAlchemy rigoureux (`0001→0009`), idempotence, jobs avec leases, isolation propriétaire forte ; pénalisé par `history_api.py` monolithique (1 016 lignes), génération de brouillons synchrone bloquante, et modules non branchés (`extract_tasks_for_message`, `GmailWebOAuthService`). |
| **Connecteurs** | **72 / 100** | Gmail read-only, LinkedIn via Gmail authentifié et Telegram bot vérifiés en conditions réelles ; WhatsApp Business signé et complet en simulation ; mais OAuth web non routé, pas de sync Gmail/Telegram dans `supervisor.py`, et pilote Meta réel non exécuté. |
| **Intelligence Artificielle / ML** | **74 / 100** | Pipeline CPU-first cohérent, apprentissage personnalisé opt-in **réel** (pas seulement journalisé) avec garde P1 et sérialisation JSON sans `pickle`, garde prompt-injection solide ; pénalisé par un dataset synthétique très petit (118 lignes), absence de calibration probabiliste, feature `piece_1` morte à l’entraînement, OCR bloqué localement sans `tesseract`, et `extract_tasks_for_message` non câblé au worker. |
| **Rappels & Fonctionnement Cloud** | **68 / 100** | Architecture d’autorité unique, IDs stables, outbox persistante et parité Python/Node très propre en simulation ; pénalisé par l’absence de transport cloud réel (`SimulatedCloudTransport` uniquement), l’écart TZDB `Africa/Casablanca` Python/Node et l’absence de test live Google Apps Script. |
| **Sécurité & Confidentialité** | **71 / 100** | Chiffrement au repos, Argon2id, 0 secret dans 176 fichiers, isolation multi-tenant, non-envoi autonome IA **vérifié** ; pénalisé fortement par `enforce_production_guard` non appelé, MFA TOTP non exigé au login, rétention non exécutée, rate-limit login sur IP proxy unique, et absence d’en-têtes HTTP de sécurité sur `/api/v1/*`. |
| **Performances (Windows 8 Go CPU)** | **82 / 100** | Empreinte mémoire mesurée excellente (`140,9–145,0 MiB` RSS hors LLM), verrou `model_slot` efficace, PDF en `1,8 ms`, 100 messages classés en `4,05 s` ; pénalisé par `/messages/search` qui déchiffre jusqu’à 500 messages à chaque frappe frontend (sans debounce) et l’absence de benchmark LLM/Whisper intégré dans `benchmark_local.py`. |
| **Frontend & Mobile / PWA** | **58 / 100** | Compilation TS stricte, token mémoire-only, responsive de base et 4 tests Vitest ; pénalisé par une couverture fonctionnelle partielle (rappels en lecture seule, pas de génération de brouillon, pas de VIP/MFA/Push/purge), `sw.js` cassé hors ligne pour `/assets/*`, icônes PNG iOS manquantes, promesses sans `.catch()`, et écart vs stack cible du cahier des charges (Tailwind/shadcn/TanStack Query/SSE). |
| **DevOps & Qualité / QA** | **64 / 100** | 100 tests Pytest + Ruff + Node + backup/restore + Vitest tous verts, CI définie ; pénalisé par le bug critique `127.0.0.1` dans Docker, l’absence de dépôt `.git`, `supervisor.py` mono-utilisateur, `tesseract` absent de `Dockerfile.backend`, et 4 tests frontend seulement en environnement `node` (aucun test DOM/E2E). |
| **Score global pondéré** | **71 / 100** | **Prototype avancé / Pré-V1 solide en local — Non prêt pour une mise en production publique sans corrections P0/P1.** |

---

## 2. Architecture actuelle

### Structure observée

- **Backend FastAPI (`backend/app/`, 36 modules Python)** : API REST `/api/v1/*` ([history_api.py](file:///c:/Users/PC/Documents/ChatGPT/SMART%20NOTIFY%20AI/backend/app/history_api.py), 1 016 lignes), webhook dédié WhatsApp ([whatsapp_api.py](file:///c:/Users/PC/Documents/ChatGPT/SMART%20NOTIFY%20AI/backend/app/whatsapp_api.py)), point d’entrée ([main.py](file:///c:/Users/PC/Documents/ChatGPT/SMART%20NOTIFY%20AI/backend/app/main.py)) qui sert aussi deux pages HTML locales autonomes (`/brouillons`, `/rappels`).
- **Base de données** : SQLite WAL + SQLAlchemy 2.0 ([models.py](file:///c:/Users/PC/Documents/ChatGPT/SMART%20NOTIFY%20AI/backend/app/models.py), 21 tables) + 9 migrations Alembic ([0001](file:///c:/Users/PC/Documents/ChatGPT/SMART%20NOTIFY%20AI/backend/migrations/versions/0001_local_message_history.py) à [0009](file:///c:/Users/PC/Documents/ChatGPT/SMART%20NOTIFY%20AI/backend/migrations/versions/0009_attachment_extractions.py)).
- **Chiffrement au repos** : `MultiFernet` ([db.py](file:///c:/Users/PC/Documents/ChatGPT/SMART%20NOTIFY%20AI/backend/app/db.py)) avec clé protégée par DPAPI sous Windows ([local_vault.py](file:///c:/Users/PC/Documents/ChatGPT/SMART%20NOTIFY%20AI/backend/app/local_vault.py)) ou variable `SMARTNOTIFY_DATA_KEYS`.
- **Workers & scripts (`backend/scripts/`, 16 scripts)** : file `processing_jobs` avec baux (`lease_token`, `lease_until`) et retries bornés ([jobs.py](file:///c:/Users/PC/Documents/ChatGPT/SMART%20NOTIFY%20AI/backend/app/jobs.py)), verrou inter-processus fichier `model_slot` ([model_slot.py](file:///c:/Users/PC/Documents/ChatGPT/SMART%20NOTIFY%20AI/backend/app/model_slot.py)), superviseur unifié ([supervisor.py](file:///c:/Users/PC/Documents/ChatGPT/SMART%20NOTIFY%20AI/backend/scripts/supervisor.py)).
- **Frontend (`frontend/`)** : SPA React 19 + TypeScript 5.7 + Vite 6 + CSS natif + `sw.js` + `manifest.webmanifest`.
- **Cloud Apps Script (`cloud/gmail_reminders/`, `cloud/gmail_sync/`)** : scripts Google Apps Script + suite de test Node.js (`Code.test.cjs`).
- **Déploiement** : `Dockerfile.backend`, `Dockerfile.frontend`, `docker-compose.yml`, `deploy/Caddyfile`, `.github/workflows/ci.yml`. **Absence de répertoire `.git`** (projet extrait d’une archive).

### Risques structurels identifiés (pertes de données, doublons, concurrence)

1. **Concurrence SQLite multi-conteneurs (`docker-compose.yml:1-34`)** : `api` et `worker` partagent le volume `/data/smartnotify.sqlite3` avec `busy_timeout = 5000` (`db.py:31`). Sous charge simultanée (webhook + import + classification), SQLite WAL peut renvoyer `SQLITE_BUSY` si une transaction longue dépasse 5 s.
2. **Duplication fonctionnelle des brouillons et des tâches** :
   - Deux chemins coexistent pour les brouillons : `gmail_drafts.py` (worker Gmail historique + `/brouillons`) et `assistant_service.py` (multicanal via `/messages/{id}/drafts` + `/drafts/all`), avec logique d’appel Ollama partiellement dupliquée.
   - Deux chemins coexistent pour les tâches/rappels : `gmail_reminders.py` (`scan_gmail`, appelé par `supervisor.py`) et `assistant_service.py` (`extract_tasks_for_message`, non appelé par `supervisor.py`).
3. **Divergence de contrat API** : `history_api.py` expose 50+ routes dans un seul fichier avec imports locaux dispersés dans les fonctions (`lines 198, 535, 967`), ce qui alourdit la maintenance.

---

## 3. Inventaire des fonctionnalités (état réel vérifié)

| Module / Fonctionnalité | État réel | Preuve vérifiée |
|---|---|---|
| Authentification Argon2id + sessions révocables/rotatives | **Terminé** | `history_auth.py`, `test_history.py` |
| Isolation multi-utilisateurs (`owned_reference` + `repo.owned`) | **Terminé** | `models.py`, `test_history.py`, `test_multichannel_pipeline.py` |
| Connecteur Gmail read-only (OAuth desktop + sync + pièces jointes) | **Terminé (réel vérifié antérieurement + simulé)** | `gmail.py`, `gmail_history.py`, `test_gmail.py` |
| Connecteur Gmail OAuth Web (PKCE/state) | **Partiel (non routé)** | `GmailWebOAuthService` dans `gmail_oauth.py:113`, aucune route API |
| Connecteur LinkedIn via Gmail authentifié | **Terminé (réel vérifié antérieurement + simulé)** | `linkedin.py`, `test_gmail.py` |
| Connecteur Telegram Bot (chat privé appairé, vocaux/texte/média) | **Terminé (réel vérifié antérieurement + simulé)** | `telegram.py`, `telegram_history.py`, `test_telegram_history.py` |
| Connecteur WhatsApp Business (Cloud API webhook signé HMAC) | **Simulé uniquement** | `whatsapp.py`, `whatsapp_api.py`, `test_whatsapp.py`, `test_multichannel_pipeline.py` (pilote Meta réel bloqué hors HTTPS/compte Meta) |
| Import volontaire / Partage iPhone (`POST /api/v1/ingest/share`) | **Terminé (API + UI web)** | `history_api.py:323`, `extraction_worker.py`, `test_file_extraction.py` ; Raccourci iOS documenté (`ios-shortcuts/README.md`) non exécuté sur iPhone réel |
| Extraction PDF natif (`pypdf`) + Audio (`faster-whisper`) | **Terminé (réel)** | `file_extraction.py`, `test_file_extraction.py`, `benchmark_local.py` (`1,8 ms`) |
| OCR images & PDF scannés (`tesseract`) | **Bloqué localement / Simulé en test** | Binaire `tesseract` absent sur le PC Windows et absent de `Dockerfile.backend` → retourne `state="unsupported", error_code="ocr_binary_unavailable"` |
| Classification TF-IDF + LogisticRegression (P1/P2/P3/À vérifier) | **Terminé (corpus synthétique)** | `classification.py`, `classification_examples.tsv` (118 lignes), `test_classification.py` |
| Apprentissage personnalisé opt-in + VIP + règles + rollback | **Terminé (vérifié sur données synthétiques)** | `personalization.py`, `classification_worker.py`, `test_personalization.py` |
| Brouillons locaux Qwen/Ollama sans envoi autonome | **Terminé (API synchrone + Ollama simulé en CI)** | `assistant_service.py`, `gmail_drafts.py`, `test_assistant_multichannel.py` |
| Envoi Gmail après confirmation humaine explicite (scope séparé) | **Terminé (simulé en test)** | `gmail_delivery.py`, `test_gmail_drafts.py` |
| Extraction tâches/échéances Gmail + export `.ics` | **Terminé (Gmail) / Partiel (autres canaux)** | `gmail_reminders.py` branché ; `extract_tasks_for_message` non branché au superviseur |
| Rappels Gmail cloud (PC éteint via Apps Script) | **Simulé uniquement** | `gmail_reminder_sync.py` (`SimulatedCloudTransport`), `Code.gs` + `Code.test.cjs` |
| Dashboard React/TS + PWA | **Partiel** | Build + 4 tests OK, mais fonctionnalités UI incomplètes et `sw.js` incomplet hors ligne |
| Web Push notifications | **Simulé uniquement** | `web_push.py` (`SimulatedPushTransport` uniquement, pas de lib VAPID/RFC 8291) |
| MFA TOTP + Garde de production + Rétention | **Partiel (non branché)** | Fonctions écrites dans `security_hardening.py`, mais non appliquées au login/startup/worker |
| Déploiement Docker Compose + Caddy | **Cassé en l’état** | `serve_local.py` bind `127.0.0.1` dans `Dockerfile.backend` |

---

## 4. Tableau de conformité au cahier des charges (`V1.0`) et aux 12 prompts

| Exigence | Référence | Statut | Constat factuel |
|---|---|---|---|
| **FR-01** Gmail OAuth lecture seule | CdC §5.1 | **Conforme (desktop)** / **Partiel (web)** | Scope `gmail.readonly` strict en desktop ; OAuth web non routé dans `history_api.py`. |
| **FR-02** Import texte/PDF/image/audio | CdC §5.1 | **Conforme** | `POST /api/v1/ingest/share` + validation magic/MIME/taille 10 Mio. |
| **FR-03** Déduplication `(source, remote_id)` | CdC §5.1 | **Conforme** | Contrainte `UNIQUE(source_id, remote_id)` dans `models.py:134`. |
| **FR-04 / FR-05** Affichage & filtres Inbox | CdC §5.1 | **Partiel (UI)** | API complète (`source_id`, `priority`, `kind`, `content_state`) ; UI React ne filtre que par priorité + recherche (pas de filtre source ni pagination). |
| **FR-06** Recherche texte/métadonnées | CdC §5.1 | **Partiel** | `/messages/search` borné aux 500 derniers messages, n’inclut pas `attachment_extractions`. |
| **FR-07** Telegram | CdC §5.1 / P03 | **Conforme (adapté)** | Bot privé appairé retenu (plus sûr que TDLib), vérifié en réel. |
| **FR-08 / FR-09** PDF, OCR, Audio | CdC §5.2 | **Partiel** | PDF réel (`pypdf`) et Whisper réels ; OCR bloqué sans binaire `tesseract`. |
| **FR-10 à FR-14** Classification, « À vérifier », feedback, VIP, réentraînement | CdC §5.2 | **Conforme (backend)** / **Partiel (UI)** | Backend complet et testé ; UI React n’expose pas encore la gestion VIP ni les règles mots-clés. |
| **FR-16 / FR-17** Brouillons lire/modifier/régénérer/copier | CdC §5.3 | **Partiel (UI)** | API complète ; UI React permet éditer/sauver/copier mais pas générer ni régénérer. |
| **FR-18 / NFR-04** Non-envoi autonome | CdC §1.3 / P01–P12 | **Conforme (évolution assumée)** | **Aucune voie d’envoi autonome par l’IA.** Note : le CdC V1.0 interdisait toute route d’envoi, mais les prompts 01–12 ont explicitement autorisé l’envoi Gmail *uniquement* après confirmation humaine de la version exacte, du destinataire, du compte et d’un scope séparé `gmail.send` (`gmail_delivery.py`). Les autres canaux restent `copy_only`. |
| **FR-19 / FR-20 / FR-22** Tâches, dates ambiguës, `.ics` | CdC §5.3 | **Partiel** | Gmail + `.ics` OK ; extraction multicanale non branchée au worker ; UI React ne permet pas encore de confirmer/annuler un rappel. |
| **FR-21** Web Push PWA | CdC §5.3 / P08 | **Simulé** | Endpoints API + SSRF guard OK, mais aucun envoi VAPID réel implémenté. |
| **SSE `/api/v1/events`** | CdC §10.1 | **Non implémenté** | Aucune route SSE ni polling automatique dans React. |
| **Stack UI Tailwind/shadcn/Router/TanStack Query** | CdC §8.1 | **Divergent** | Remplacé par React + CSS natif sans routeur ni TanStack Query (choix plus léger, mais non conforme à §8.1). |
| **Dépôt Git documenté** | CdC §14.1 | **Non conforme** | Aucun dossier `.git` dans le workspace. |

---

## 5. Résultats réels des tests (exécutés pendant cet audit)

Toutes les vérifications ont été relancées indépendamment le **21 décembre 2026** sur l’état exact du dossier, sans modifier aucun fichier source ni toucher à `.local/` :

| Vérification | Commande exécutée | Résultat réel | Nature |
|---|---|---|---|
| **Ruff (lint backend)** | `.\DEV_TEST_WINDOWS.cmd check` | **PASS** (`All checks passed!`) | Réel |
| **Pytest (backend complet)** | `.\DEV_TEST_WINDOWS.cmd check` | **PASS** (**100 passed** en `84,98 s`) | Réel (DB/API/migrations/PDF/ML/sécurité) + mocks fournisseurs |
| **Node.js (`Code.test.cjs`)** | `.\DEV_TEST_WINDOWS.cmd check` | **PASS** (`1/1`, `235,6 ms`) | Simulé (Gmail Apps Script mocké) |
| **Migrations + Backup/Restore isolé** | `.\DEV_TEST_WINDOWS.cmd backup-test` | **PASS** (`version=0009`, `integrity=ok`, `foreign_keys=ok`, 3 messages) | Réel (base isolée temporaire) |
| **Frontend TypeScript (`tsc --noEmit`)** | `npm run typecheck` (dans `frontend/`) | **PASS** (`0` erreur) | Réel |
| **Frontend Vitest** | `npm run test` (dans `frontend/`) | **PASS** (`4/4` tests en `29 ms`) | Réel (environnement `node`, sans rendu DOM) |
| **Frontend Build Vite** | `npm run build` (dans `frontend/`) | **PASS** (`dist/assets/index-*.js` `241,04 kB`, gzip `74,71 kB`) | Réel |
| **Benchmark local Windows 8 Go** | `python -X utf8 backend\scripts\benchmark_local.py` | **PASS** (100 msgs ingest `2237,1 ms`, classify `4050,1 ms`, PDF `1,8 ms`, RSS `144,97 → 140,92 MiB`) | Réel (OCR `unsupported` car `tesseract` absent) |
| **Scan secrets dans les sources** | Script Python sur `176` fichiers (hors `.local/`, `.venv/`, `node_modules/`) | **PASS** (`0` secret détecté) | Réel (statique) |

**Vérifications impossibles sans ressources/autorisations externes (documentées honnêtement) :**
- Test réel `docker compose up` (non lancé pour ne pas altérer d’environnement/images ni déployer ; bug `127.0.0.1` prouvé statiquement par lecture directe de `Dockerfile.backend:25` et `serve_local.py:36`).
- OCR réel sur images/PDF scannés (binaire `tesseract` non installé sur le PC).
- Tests live Google Apps Script, Meta WhatsApp Business Cloud API, Web Push iPhone Safari HTTPS (exigent comptes/domaine HTTPS externes et autorisation explicite).
- Audit CVE automatisé via `pip-audit` / `npm audit` (pas d’accès réseau dans la sandbox).

---

## 6. Vulnérabilités et failles de sécurité identifiées

### Vérification impérative : Non-envoi autonome par l’IA

- **Constat vérifié :** **CONFORME.**
  - `backend/app/assistant_service.py` et `backend/app/gmail_drafts.py` n’importent ni `GmailDelivery` ni aucun endpoint `/messages/send` ; ils écrivent uniquement dans `DraftResponse` (`state="generated"`).
  - La seule voie d’envoi réseau du projet est `GmailDelivery.send()` (`backend/app/gmail_delivery.py:290-380`), qui impose **tous** les verrous suivants :
    1. `draft.state == "approved"` (`line 106`) et `draft.version == command.version` (`line 292`) ;
    2. `recipient == command.recipient` recalculé depuis les en-têtes Gmail réels (`line 301`) ;
    3. Compte Gmail actif identique (`source.kind == "gmail"`, `account.email` vérifié via Google `userinfo` lors de `authorize()`, `lines 169-174`) ;
    4. Scope OAuth séparé `SEND_SCOPES` stocké dans `send_oauth_ciphertext` distinct du jeton `readonly` (`lines 147-155, 224`) ;
    5. Déduplication atomique via `SendRequest(user_id, draft_id, draft_version)` (`lines 250-287`).
  - Les canaux Telegram, WhatsApp, LinkedIn et Manuel n’ont **aucune** route ni logique d’envoi.

### Liste détaillée des vulnérabilités

#### SEC-01 — Garde de production jamais invoquée au démarrage
- **Fichier & lignes :** `backend/app/security_hardening.py:48-58`, `backend/app/main.py:37-65`, `backend/scripts/serve_local.py:22-90`
- **Description :** `enforce_production_guard()` est définie et testée en unitaire, mais n’est appelée nulle part dans le cycle de démarrage réel.
- **Preuve :** Recherche globale (`Select-String`) sur `backend/app/*.py` et `backend/scripts/*.py` : aucune occurrence hors sa définition.
- **Impact :** En production (`SMARTNOTIFY_ENV=production`), un déploiement peut démarrer avec `--demo`, une clé API faible ou des réglages par défaut dangereux sans blocage.
- **Criticité :** **Élevée**
- **Solution recommandée :** Appeler `enforce_production_guard(demo=demo)` au début de `serve_local.py:main()` et dans `create_app()`.
- **Dépendances :** Aucune.

#### SEC-02 — MFA TOTP contournable au login
- **Fichier & lignes :** `backend/app/history_auth.py:101-125`, `backend/app/history_api.py:182-188`, `backend/app/security_hardening.py:103-149`
- **Description :** L’utilisateur peut activer TOTP via `/auth/mfa/enroll` + `/auth/mfa/verify`, mais `login()` ne vérifie jamais la présence ni la validité d’un code TOTP (ou code de secours) lorsque `security.mfa_totp.enabled` vaut `True`.
- **Preuve :** Lecture directe de `history_auth.py:101-125` (`Login` ne comporte que `username` et `password`).
- **Impact :** Faux sentiment de sécurité ; un attaquant disposant du mot de passe obtient une session complète même si le MFA est « activé ».
- **Criticité :** **Élevée**
- **Solution recommandée :** Ajouter un champ optionnel `totp_code: str | None = None` à `Login`, vérifier `PREF_MFA` dans `login()` (et consommer les codes de secours à usage unique), et renvoyer `401` (ou défi MFA dédié) si absent/invalide.
- **Dépendances :** Mise à jour du formulaire de login React (`frontend/src/App.tsx`).

#### SEC-03 — Politique de rétention RGPD non appliquée
- **Fichier & lignes :** `backend/app/security_hardening.py:152-171`, `backend/scripts/supervisor.py:32-44`
- **Description :** `PATCH /api/v1/privacy/retention` persiste `raw_days`, `normalized_days`, `attachment_days`, mais aucun worker ne supprime les enregistrements dépassant ces délais.
- **Preuve :** Absence de toute lecture de `PREF_RETENTION` dans `supervisor.py` ou tout autre worker.
- **Impact :** Non-conformité à la promesse de rétention configurée par l’utilisateur ; accumulation indéfinie de données sensibles et d’espace disque.
- **Criticité :** **Élevée**
- **Solution recommandée :** Ajouter une tâche `enforce_retention(db, owner_id)` exécutée périodiquement par `supervisor.py`, suivie d’un `PRAGMA incremental_vacuum` / `VACUUM` planifié après purge.
- **Dépendances :** Aucune.

#### SEC-04 — Limitation de débit login vulnérable derrière reverse proxy (DoS global)
- **Fichier & lignes :** `backend/app/history_api.py:184`, `backend/scripts/serve_local.py:39`
- **Description :** `login_route` utilise `request.client.host` avec `proxy_headers=False`. Derrière Caddy (`docker-compose.yml`), toutes les requêtes proviennent de la même IP interne du conteneur proxy : 8 tentatives échouées bloquent tous les utilisateurs légitimes.
- **Preuve :** `history_api.py:184` (`client = request.client.host if request.client else "local"`) et `serve_local.py:39`.
- **Impact :** Déni de service trivial sur l’authentification en déploiement hébergé.
- **Criticité :** **Moyenne**
- **Solution recommandée :** Activer `proxy_headers=True` avec `forwarded_allow_ips` restreint au réseau Docker privé, et combiner le rate-limit par IP réelle + par `username`.
- **Dépendances :** Configuration reverse proxy (`deploy/Caddyfile`).

#### SEC-05 — En-têtes HTTP de sécurité absents sur `/api/v1/*` et CSP laxiste sur `/brouillons` et `/rappels`
- **Fichier & lignes :** `backend/app/main.py:55-67`, `deploy/Caddyfile:4-9`
- **Description :** Les routes API ne renvoient pas `X-Content-Type-Options`, `Cache-Control: no-store` ni `Referrer-Policy` ; les pages HTML locales utilisent `script-src 'unsafe-inline'` ; `Caddyfile` omet `Content-Security-Policy` et `Strict-Transport-Security`.
- **Preuve :** Lecture de `main.py:55-67` et `deploy/Caddyfile:4-9`.
- **Impact :** Défense en profondeur réduite contre XSS/clickjacking/mise en cache intermédiaire.
- **Criticité :** **Moyenne**
- **Solution recommandée :** Ajouter un middleware FastAPI posant `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` sur `/api/*`, et durcir `Caddyfile` avec CSP strict + HSTS en TLS.
- **Dépendances :** Aucune.

#### SEC-06 — Purge RGPD sans `VACUUM` SQLite (rémanence de blocs chiffrés)
- **Fichier & lignes :** `backend/app/security_hardening.py:213-263`
- **Description :** `purge_owner_data()` supprime les lignes en base (les cascades `ON DELETE CASCADE` nettoient `attachments`, `attachment_extractions`, `classifications`, `voice_recordings`), mais n’exécute pas `VACUUM` ni rotation de clé.
- **Preuve :** `security_hardening.py:230-263`.
- **Impact :** Les pages SQLite libérées conservent les anciens octets chiffrés sur disque jusqu’à réécriture.
- **Criticité :** **Faible**
- **Solution recommandée :** Exécuter `VACUUM` (hors transaction) ou `PRAGMA secure_delete = ON` sur la connexion SQLite (`db.py:29-31`).
- **Dépendances :** Aucune.

---

## 7. Bugs, écarts et dette technique

#### BUG-01 — `Dockerfile.backend` bind sur `127.0.0.1` (Docker Compose cassé)
- **Fichier & lignes :** `Dockerfile.backend:25`, `backend/scripts/serve_local.py:36`, `deploy/Caddyfile:12`
- **Description :** `serve_local.py` passe `host="127.0.0.1"` à `uvicorn.run(...)` sans option `--host`. Dans Docker, le conteneur `proxy` (Caddy) ne peut jamais joindre `api:8000`.
- **Preuve :** Lecture directe de `serve_local.py:36` et `Dockerfile.backend:25`.
- **Impact :** Déploiement conteneurisé totalement inopérant (`502 Bad Gateway` sur 100 % des routes `/api/*`).
- **Criticité :** **Critique**
- **Solution recommandée :** Ajouter `--host` (défaut `127.0.0.1` en local, `0.0.0.0` dans `Dockerfile.backend`).
- **Dépendances :** Aucune.

#### BUG-02 — `extract_tasks_for_message` non branché dans `supervisor.py`
- **Fichier & lignes :** `backend/app/assistant_service.py:314`, `backend/scripts/supervisor.py:32-44`
- **Description :** L’extraction de tâches/échéances multicanale (Telegram, WhatsApp, import manuel, pièces jointes extraites) existe mais n’est appelée par aucun worker ni route. `supervisor.py` n’appelle que `scan_gmail()`.
- **Preuve :** `Select-String` sur `backend/` : 0 appel hors tests.
- **Impact :** Les réunions et échéances reçues par Telegram, WhatsApp ou import volontaire ne créent jamais de tâche/rappel automatiquement.
- **Criticité :** **Élevée**
- **Solution recommandée :** Enchaîner `extract_tasks_for_message` dans `supervisor.py` (ou via job `extract_tasks`) après classification/extraction.
- **Dépendances :** Aucune.

#### BUG-03 — `GmailWebOAuthService` non exposé en routes HTTP
- **Fichier & lignes :** `backend/app/gmail_oauth.py:113`, `backend/app/history_api.py`
- **Description :** Le flux OAuth web PKCE/state est codé et testé, mais aucune route `/api/v1/sources/gmail/connect` ni `/callback` n’est enregistrée dans FastAPI.
- **Preuve :** `Select-String` sur `backend/app/*.py` : 0 appel dans `history_api.py`.
- **Impact :** Impossible de connecter Gmail depuis le navigateur web/PWA en mode hébergé (seul le script desktop Windows `serve_gmail.py` fonctionne).
- **Criticité :** **Élevée**
- **Solution recommandée :** Exposer les routes `/sources/gmail/connect` (retournant l’URL Google + `state` persisté avec TTL) et `/sources/gmail/callback` (vérifiant `state` + échange PKCE).
- **Dépendances :** URL HTTPS de redirection déclarée dans Google Cloud Console.

#### BUG-04 — Service Worker `sw.js` ne met pas en cache les assets Vite (`/assets/*.js`, `/assets/*.css`)
- **Fichier & lignes :** `frontend/public/sw.js:5-31`
- **Description :** Seuls `/`, `/index.html`, `/manifest.webmanifest`, `/icon.svg` sont pré-cachés. Hors ligne, la requête vers `/assets/index-*.js` échoue et le fallback renvoie `/index.html` (HTML au lieu de JS).
- **Preuve :** Lecture de `frontend/public/sw.js:5-31` et sortie `vite build` (`dist/assets/index-XUkQJexr.js`).
- **Impact :** Écran blanc hors ligne ; mode offline PWA non fonctionnel.
- **Criticité :** **Élevée**
- **Solution recommandée :** Mettre en cache les assets statiques `/assets/*` en stratégie cache-first (en maintenant l’exclusion stricte de `/api/*`) ou générer le précachage au build (`vite-plugin-pwa`).
- **Dépendances :** Optionnellement `vite-plugin-pwa` (ou mise en cache dynamique de `/assets/*` dans `sw.js`).

#### BUG-05 — Feature `piece_1` (pièce jointe) morte à l’entraînement du classificateur
- **Fichier & lignes :** `backend/app/classification.py:173-195`
- **Description :** `LocalClassifier.__init__` appelle `features(normalize(example.text), example.source, False)` avec `has_attachment=False` pour 100 % des exemples `train`, `validation` et `extra_training`.
- **Preuve :** Lecture de `classification.py:174, 181, 193`.
- **Impact :** Le token `piece_1` n’existe jamais dans le vocabulaire TF-IDF ; la présence d’une pièce jointe a un poids exactement nul lors de l’inférence.
- **Criticité :** **Moyenne**
- **Solution recommandée :** Ajouter une colonne `has_attachment` au dataset `classification_examples.tsv` et transmettre la vraie présence de pièce jointe dans `_extract_training_feedback()`.
- **Dépendances :** Aucune.

#### BUG-06 — Recherche `/messages/search` appelée à chaque frappe sans debounce + promesses non catchées en UI
- **Fichier & lignes :** `frontend/src/App.tsx:76-82, 107, 449-453, 484, 496-498`
- **Description :** `searchQuery` est dans les dépendances de `loadTab`, qui est déclenché par `useEffect` à chaque caractère tapé (déchiffrant jusqu’à 500 messages en Python à chaque frappe). Par ailleurs, plusieurs appels `api.request(...).then(...)` n’ont pas de `.catch(...)`.
- **Preuve :** Lecture de `frontend/src/App.tsx:76-108` et `449-500`.
- **Impact :** Saturation CPU/SQLite inutile lors de la saisie et rejets de promesses non gérés dans la console.
- **Criticité :** **Moyenne**
- **Solution recommandée :** Debouncer la recherche (300 ms) et encapsuler toutes les mutations dans `try/catch` avec affichage dans `errorMsg`.
- **Dépendances :** Aucune.

#### BUG-07 — `supervisor.py` mono-utilisateur et incomplet (pas de sync Gmail/Telegram)
- **Fichier & lignes :** `backend/scripts/supervisor.py:55-76`, `docker-compose.yml:22`
- **Description :** `supervisor.py` exige un `--owner` unique et quitte en erreur (code `1`) si l’utilisateur n’existe pas encore (boucle de redémarrage Docker). Il ne lance ni la sync Gmail ni le polling Telegram.
- **Preuve :** Lecture de `supervisor.py:61-67`.
- **Impact :** En hébergement 24/7, la collecte Gmail/Telegram ne tourne pas dans le worker unifié.
- **Criticité :** **Moyenne**
- **Solution recommandée :** Itérer sur tous les `User` actifs (avec délai gracieux si aucun compte créé) et intégrer les connecteurs activés sous verrou par source.
- **Dépendances :** Aucune.

#### BUG-08 — Génération de brouillons bloquante (synchrone jusqu’à 60 s)
- **Fichier & lignes :** `backend/app/history_api.py:727-755`
- **Description :** `POST /messages/{id}/drafts` et `POST /drafts/{id}/regenerate` appellent Ollama directement dans le thread de requête HTTP (timeout 60 s) au lieu d’enfiler un `ProcessingJob`.
- **Preuve :** Lecture de `history_api.py:727-755`.
- **Impact :** Risque de timeout proxy/navigateur sur CPU 8 Go et non-respect de CdC §4.3.
- **Criticité :** **Moyenne**
- **Solution recommandée :** Enfiler un job `generate_draft` (HTTP `202 Accepted`) traité par le worker sous `model_slot`.
- **Dépendances :** Aucune.

#### BUG-09 — `manifest.webmanifest` / `index.html` sans icône PNG iOS et login pré-rempli `demo`
- **Fichier & lignes :** `frontend/public/manifest.webmanifest:11-18`, `frontend/index.html:10`, `frontend/src/App.tsx:27`
- **Description :** Safari iOS ignore les icônes SVG pour l’écran d’accueil (nécessite `apple-touch-icon` PNG 180×180 et PNG 192/512 dans le manifest). De plus, `username` est initialisé à `'demo'` même en build de production.
- **Preuve :** Lecture des trois fichiers cités.
- **Impact :** Icône générique sur iPhone et défaut UX risqué en production.
- **Criticité :** **Faible**
- **Solution recommandée :** Générer des icônes PNG 180/192/512 et laisser `username` vide par défaut hors mode dev.
- **Dépendances :** Aucune.

---

## 8. Audit détaillé de l’IA/ML et des performances

### Qualité ML & apprentissage réel

- **Le système apprend-il réellement des corrections utilisateur ?** **OUI.** Contrairement à un simple enregistrement de feedback, `train_user_model()` (`backend/app/personalization.py:216-326`) :
  1. Exige un opt-in explicite (`training_opt_in`) et un consentement par correction (`allow_training`) ;
  2. Exige au moins 6 corrections et 2 classes distinctes ;
  3. Réentraîne réellement un `LocalClassifier` avec `extra_training` pondéré (`2.0`) ;
  4. Refuse la promotion si le rappel P1 baisse sur le jeu de référence ;
  5. Sérialise le modèle en JSON chiffré sans `pickle`, puis `classification_worker.py:130` charge effectivement ce modèle personnalisé via `load_owner_classifier()`.
- **Limites réelles constatées :**
  - **Taille du dataset (`classification_examples.tsv`) :** `118` lignes synthétiques au total (`72` train, `21` validation, `25` test ; `0` chevauchement exact entre splits). Les métriques `25/25` (`p1_recall=1.0`) prouvent l’absence de régression fonctionnelle, **pas** la généralisation sur des boîtes réelles bruitées.
  - **Absence de calibration :** `LogisticRegression(C=8)` sans calibration tend à sur-estimer les probabilités sur 72 exemples.
  - **Fragilité `from_safe_dict` :** `classification.py:287-288` manipule les attributs privés `_tfidf.idf_` et `_tfidf._idf_diag` de scikit-learn (risque de casse lors d’une mise à jour mineure).
  - **Améliorations compatibles 8 Go CPU :** élargir le corpus de validation à 300–500 exemples réalistes (multi-domaines + darija/arabizi), passer à `C=2` ou calibration `CalibratedClassifierCV` (ou température de Platt sur validation), activer `has_attachment` à l’entraînement, et corriger le branchement de `extract_tasks_for_message`.

### Performances mesurées (Windows, ~7,41 Go RAM utilisables, CPU sans GPU)

- **Benchmark réel (`benchmark_local.py`, 21/12/2026) :**
  - Ingestion chiffrée de 100 messages : **`2 237,1 ms`** (`~22 ms/msg`)
  - Classification de 100 messages : **`4 050,1 ms`** (`~40 ms/msg`)
  - Extraction PDF natif (`pypdf`) : **`1,8 ms`** (worker complet : **`54,5 ms`**)
  - Empreinte mémoire processus API/worker (hors Whisper/Ollama) : **`144,97 MiB → 140,92 MiB` RSS** (très sobre).
- **Modèles lourds :** `model_slot` (`backend/app/model_slot.py`) empêche le chargement simultané de Whisper et Qwen2.5 1.5B Q4 (`keep_alive: 0`, `num_gpu: 0`, `num_ctx: 2048`), ce qui est adapté à 8 Go RAM.
- **Dépendances :** `backend/requirements.txt` est propre et léger (15 paquets directs, pas de PyTorch/TensorFlow). Dans `.venv`, `ctranslate2` + `onnxruntime` + `av` sont issus de `faster-whisper`. Côté `frontend/package.json`, `jsdom` est installé en `devDependency` mais inutilisé puisque `vite.config.ts` utilise `environment: 'node'`.

---

## 9. Fonctionnalités manquantes (pour une V1 complète et déployable 24/7)

1. **Transport Web Push réel (VAPID / RFC 8291)** dans `backend/app/web_push.py` + interface d’abonnement Push dans `frontend/src/App.tsx`.
2. **Transport Cloud Sync réel (HTTP/Apps Script ou bascule complète vers backend hébergé 24/7)** — en mode hébergé 24/7, Google Apps Script devient redondant si le backend hébergé envoie directement les Web Push/emails.
3. **Routes HTTP OAuth Web Gmail** (`/sources/gmail/connect`, `/callback`) branchées sur `GmailWebOAuthService`.
4. **Écrans React manquants** : confirmation/report/annulation des rappels, génération/régénération de brouillons, flux de confirmation d’envoi Gmail (actuellement seulement dans `draft_review.html`), gestion VIP & mots-clés, MFA TOTP, rétention, export et purge RGPD, pagination & filtre par source dans l’Inbox.
5. **Mises à jour temps réel (SSE `/api/v1/events` ou polling borné)** dans le frontend.
6. **OCR réel en conteneur et local** (`tesseract-ocr` + `tesseract-ocr-fra`/`ara`/`eng` dans `Dockerfile.backend`).
7. **Initialisation d’un dépôt Git (`.git`)** pour activer la CI GitHub Actions et le suivi de versions.

---

## 10. Estimation argumentée de l’avancement par module

| Module | Avancement estimé | Base factuelle |
|---|---:|---|
| Stockage chiffré, migrations, auth de base | **90 %** | Schéma `0009` + backup/restore + Argon2id OK ; manque MFA au login, rétention active, `VACUUM`. |
| Connecteurs (Gmail, LinkedIn, Telegram, WhatsApp, Share) | **75 %** | 3 connecteurs validés en réel, WhatsApp & Share complets en test ; manque OAuth web routé, sync dans `supervisor.py`, pilote Meta réel. |
| Extraction multimodale (PDF, Audio, OCR) | **75 %** | PDF et Audio réels OK ; OCR bloqué sans `tesseract` binaire. |
| Classification & personnalisation ML | **85 %** | Pipeline + opt-in + rollback réels ; manque calibration, `piece_1` en train, dataset plus riche. |
| Brouillons, tâches & `.ics` | **80 %** | Non-envoi strict garanti, `.ics` OK ; manque génération asynchrone et branchement `extract_tasks_for_message` au superviseur. |
| Rappels cloud (PC éteint) | **65 %** | Logique/outbox/parité Node très propres ; transport cloud réel non implémenté. |
| Frontend React / PWA / Web Push | **50 %** | Base fonctionnelle compilée ; manque ~50 % des écrans métier, cache offline `/assets/*`, icônes PNG iOS, transport Push VAPID. |
| DevOps, Docker & Déploiement 24/7 | **55 %** | Fichiers présents mais bug critique `127.0.0.1`, pas de `.git`, `tesseract` absent, `supervisor.py` mono-user. |
| **Avancement global V1 réelle déployable** | **~72 %** | **100 % des prompts exécutés sur le périmètre local testable, mais ~28 % de travail d’intégration/durcissement reste avant une mise en prod 24/7.** |

---

## 11. Recommandations techniques

1. **Corriger immédiatement le binding Docker et la garde de production** (`--host 0.0.0.0` dans `Dockerfile.backend`, appel obligatoire de `enforce_production_guard` dans `serve_local.py` et `main.py`).
2. **Fermer les 3 trous de sécurité fonctionnelle** : vérification MFA TOTP dans `login()`, exécution effective de la rétention dans `supervisor.py`, et gestion `X-Forwarded-For` sécurisée derrière Caddy.
3. **Finaliser le câblage backend déjà codé** : brancher `extract_tasks_for_message` dans `supervisor.py`, exposer `GmailWebOAuthService` en routes FastAPI, rendre `supervisor.py` multi-utilisateurs et déplacer la génération de brouillons en job asynchrone.
4. **Compléter la PWA avant le pilote iPhone** : cacher `/assets/*` dans `sw.js`, ajouter les icônes PNG iOS, brancher un vrai transport Web Push VAPID (ex. `pywebpush` ou implémentation `cryptography` ES256/ECE), et ajouter les écrans React manquants (rappels, génération brouillons, VIP, MFA, Push, purge).
5. **Découper `history_api.py`** en sous-routeurs par domaine (`auth`, `messages`, `drafts`, `reminders`, `sources`, `personalization`, `privacy`) pour réduire la dette technique.
6. **Initialiser Git** (`git init`) et ajouter des tests frontend DOM (`@testing-library/react` sous `jsdom`) + 1 test d’intégration `docker compose` en CI.

---

## 12. Plan d’action priorisé

### Phase P0 — Bloquant avant tout déploiement ou pilote hébergé (1–2 jours)
1. **[Critique — BUG-01]** Ajouter `--host` à `serve_local.py` (`0.0.0.0` dans `Dockerfile.backend`) et vérifier le routage Caddy → API.
2. **[Élevée — SEC-01]** Brancher `enforce_production_guard()` dans `serve_local.py` et `create_app()`.
3. **[Élevée — SEC-02]** Exiger la vérification TOTP (ou code de secours à usage unique) dans `history_auth.py:login()` lorsque le MFA est activé.
4. **[Élevée — BUG-04]** Corriger `frontend/public/sw.js` pour cacher `/assets/*` (jamais `/api/*`) et ajouter les icônes PNG iOS.

### Phase P1 — Intégration V1 complète (3–5 jours)
5. **[Élevée — SEC-03]** Implémenter l’exécution périodique de la politique de rétention + `PRAGMA secure_delete = ON` / `VACUUM`.
6. **[Élevée — BUG-02 & BUG-07]** Brancher `extract_tasks_for_message` dans `supervisor.py` et rendre le superviseur multi-utilisateurs + tolérant au démarrage à vide.
7. **[Élevée — BUG-03]** Exposer `GmailWebOAuthService` via `/api/v1/sources/gmail/connect` et `/callback`.
8. **[Élevée]** Implémenter un vrai transport Web Push VAPID (RFC 8291) dans `web_push.py` et ajouter l’abonnement Push dans l’UI React.
9. **[Moyenne]** Compléter `frontend/src/App.tsx` (actions rappels, génération/régénération brouillons, VIP, MFA, purge, pagination, debounce recherche, `.catch()` partout).

### Phase P2 — Qualité, IA & Ops (2–3 jours)
10. **[Moyenne — SEC-04 & SEC-05]** Durcir les en-têtes HTTP de sécurité sur `/api/v1/*` + `Caddyfile` (CSP/HSTS) et le rate-limit derrière proxy.
11. **[Moyenne — BUG-05 & BUG-08]** Corriger `has_attachment` à l’entraînement du classificateur, calibrer les probabilités, et passer la génération de brouillons en job asynchrone.
12. **[Faible/Ops]** Ajouter `tesseract-ocr` (+ packs `fra`/`eng`/`ara`) dans `Dockerfile.backend`, découper `history_api.py`, initialiser `.git` et enrichir les tests DOM frontend.

---

## Verdict final : Prêt pour la prochaine étape ?

- **Pour poursuivre en développement local / soutenance technique contrôlée :** **OUI (avec réserves documentées)** — le cœur backend, le chiffrement, le non-envoi autonome et les 100 tests Pytest + Node + Vitest passent intégralement.
- **Pour la prochaine étape « Déploiement hébergé 24/7 + pilote mobile iPhone » :** **NON (NO-GO en l’état)** tant que les **4 correctifs P0** (`BUG-01` Docker `127.0.0.1`, `SEC-01` production guard, `SEC-02` MFA au login, `BUG-04` cache offline `sw.js`) et les **éléments P1** (transport Web Push VAPID réel, OAuth web routé, écrans React manquants) ne sont pas corrigés.
- **Impact sur les 12 prompts de continuation :** Les 12 prompts sont déjà exécutés, mais si vous relancez une phase de consolidation (Prompt 13 / correctif pré-prod), il faudra y intégrer explicitement **un test de fumée Docker/Caddy réel**, **un test d’enforcement MFA sur `/auth/login`**, **un test de démarrage bloqué en `SMARTNOTIFY_ENV=production`**, et **des tests frontend DOM avec couverture des parcours complets** afin d’éviter que des modules unitaires testés isolément restent non branchés.
