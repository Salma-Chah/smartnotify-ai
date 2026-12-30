# Résultats de vérification du prototype Whisper

Vérifications du 13 décembre 2026 sur Windows, avec Python 3.12.10, faster-whisper 1.2.1, PyAV 18.1.1 et Whisper Tiny multilingue en CPU INT8.

| Vérification | Résultat |
|---|---|
| `INSTALLER_WINDOWS.cmd` | L’environnement local a été réutilisé. Le modèle en cache a été chargé et a transcrit la voix de démonstration. |
| Tests automatisés | 21 réussis, dont un test qui décode un WAV avec les dépendances installées. |
| `TRANSCRIRE_VOCAL_WINDOWS.cmd`, français | 7,4 s de parole synthétique. « Bonjour, j'ai une réunion de main à 10 heures. Merci de préparer le rapport. » |
| `TRANSCRIRE_VOCAL_WINDOWS.cmd`, anglais | 6,7 s de parole synthétique. « Hello. This is a transcription test. I have a meeting tomorrow at 10 in the morning. » |
| API HTTP locale | Santé `200`, transcription sans clé `401`, transcription avec clé `200` sur l’échantillon français. Le fichier temporaire de la requête a été supprimé. |

Le modèle a séparé « demain » en « de main » sur l’échantillon français. La précision sur des vocaux humains et sur le darija reste à mesurer. Les vérifications ont utilisé des voix synthétiques générées localement.

PyAV 19 retirait une option de décodage utilisée par faster-whisper 1.2.1. Les dépendances du projet conservent une version compatible de PyAV. [Ticket faster-whisper n° 1589](https://github.com/SYSTRAN/faster-whisper/issues/1589)

## Connecteur Telegram

- **26 tests automatisés réussis**. Les tests Telegram couvrent l'association et la dissociation, le filtrage des sources, la limite de téléchargement, la reprise après une erreur réseau, le traitement d'un webhook existant et les délais de réessai.
- La simulation de la Bot API a livré un vocal OGG/Opus de 7,4 s au véritable modèle Whisper Tiny. Le résultat en français contenait « J'ai une réunion demain à 10 heures. Merci de préparer le rapport. »
- L'essai avec un compte et un bot Telegram réels nécessite le jeton du bot.

### Réglage pour les vocaux en français

Le premier réglage utilisait Whisper `base` en CPU INT8, avec le français sélectionné et une largeur de faisceau de 5. Un vocal OGG/Opus synthétique fourni par une simulation de Telegram a confirmé le passage de la langue et du modèle entre le lanceur et Whisper.

Le lanceur Telegram en français utilise désormais Whisper `small`. Sur le vocal de 13,6 s fourni pour le test, ce modèle a correctement identifié le numéro de salle et l’heure, à la fois sur le WAV et après encodage en OGG/Opus. Les **28 tests automatisés** passent.

## API d’historique local

La suite complète contient **40 tests réussis**. Elle couvre la migration aller-retour, les clés étrangères, la persistance après réouverture, la déduplication, la pagination, l’isolation des comptes, la révocation des sessions, les limites de requête, l’édition concurrente des brouillons, le chiffrement, la restauration d’une sauvegarde et la reprise de jobs.

L’essai depuis le lanceur de démo a également vérifié, sur le serveur HTTP local, la connexion du compte fictif et la lecture de ses trois messages, d’un brouillon, d’une tâche et d’un rappel.

### Archivage des vocaux Telegram

La suite complète contient **45 tests réussis sous Windows**. Le scénario Telegram simulé a archivé l’audio et le texte, rouvert la même base, vérifié l’absence de doublon au redémarrage et téléchargé le fichier avec le compte propriétaire. Il couvre aussi une panne de transcription suivie d’une reprise depuis le fichier déjà chiffré, l’isolation des comptes et l’ouverture répétée du coffre DPAPI Windows.

Le 14 décembre 2026, un test isolé avec le véritable modèle Whisper Small a retrouvé, depuis un nouveau processus, la transcription et les octets du vocal original à l’identique. Sur le bot réel, le chat associé a été repris au démarrage. Après réception d’un vocal, un autre processus Windows a rouvert la base et vérifié que l’audio était décodable et que la transcription était lisible.

## Connecteurs multicanaux

Le 14 décembre 2026, les **60 tests automatisés** ont réussi sous Windows.

- Gmail simulé couvre le consentement OAuth, le chiffrement des jetons, le rafraîchissement, la reprise après redémarrage ou expiration du curseur, les quotas, le téléchargement par le compte propriétaire et la désassociation.
- LinkedIn simulé couvre l’authentification de l’expéditeur, l’exclusion des notifications insuffisamment authentifiées, la priorité VIP et le signalement d’un message privé sans aperçu.
- WhatsApp Business simulé couvre le défi, les signatures invalides, la sélection du compte et du numéro, le refus des corps trop volumineux, la déduplication, l’isolement des comptes et l’échec sûr pour les médias indisponibles ou incohérents.
- Le lanceur Gmail Windows répond à `--help`. L’API de démo a été relancée en HTTP sur la boucle locale. La documentation OpenAPI présente les nouvelles routes et le compte de test retrouve ses trois messages. Le webhook reste désactivé en mode démo.
- Sur une copie de la base utilisée avec le bot, la migration `0002` vers `0003` a conservé à l’identique les deux enregistrements chiffrés et leurs deux messages.

Le premier import Gmail réel a été vérifié le 14 décembre 2026, après le consentement Google en lecture seule. Le compte associé, le curseur de synchronisation et les messages importés ont été retrouvés lors d’une lecture indépendante de la base locale. Les deux messages Telegram restaient présents.

Le 15 décembre 2026, une synchronisation incrémentale a importé des alertes emploi réelles sous la source **LinkedIn via Gmail**. Les notifications typées `job_alert` ont été retrouvées après réouverture de l’historique. Le test de régression couvre les sujets dynamiques et le refus lorsque Gmail ne fournit aucun résultat d’authentification. La suite complète est passée avec **61 tests**.

Le 15 décembre 2026, trois autres courriels authentifiés ont été importés deux fois dans un historique temporaire et chiffré. Après réouverture, il contenait un avis de message privé, une invitation à se connecter et une invitation acceptée, chacun présent une seule fois. Les trois courriels affichaient leur type et leur sujet. Le contenu du message privé était indiqué comme indisponible. La suite complète est passée avec **64 tests**.

Le serveur dédié au webhook WhatsApp Business a été vérifié en HTTP sur la boucle locale. Il a renvoyé le défi de vérification, refusé un événement sans signature et archivé un seul message chiffré après deux livraisons signées du même événement fictif. Les routes de connexion, d’historique et de transcription renvoyaient `404` sur ce serveur. Les **64 tests** passent. Le pilote Meta réel attend une configuration d’application et une URL HTTPS.

## Classification des messages

Le 15 décembre 2026, les **67 tests automatisés** ont réussi sous Windows. Les vérifications couvrent la reprise de l’historique, la conservation des priorités manuelles, le respect du périmètre des sources et le refus d’écrire à partir d’un travail dont la réservation a expiré.

Sur 21 exemples synthétiques tenus à part, le modèle a retrouvé les 21 résultats attendus, avec sept exemples par langue en français, anglais et arabe. L’évaluation inclut trois messages ambigus attendus dans « À vérifier ». Ce jeu de test mesure la qualité sur des exemples synthétiques. Une mesure de précision sur des messages réels nécessite des priorités vérifiées par l’utilisateur.

Après sauvegarde et migration `0003` vers `0004`, le classement de l’historique local a traité 354 messages en environ 38 secondes. Les résultats ont été retrouvés après réouverture de la base, avec 354 travaux terminés et aucune violation des clés étrangères. Un deuxième passage n’a créé aucune nouvelle classification. Dans une base de test distincte, le mode surveillance a classé un message synthétique ajouté après le démarrage. L’API a ensuite renvoyé sa priorité, l’urgence et le motif, et le filtre P1 l’a retrouvé.

| Source | P1 | P2 | P3 | À vérifier | Total |
|---|---:|---:|---:|---:|---:|
| Gmail | 4 | 14 | 115 | 217 | 350 |
| LinkedIn via Gmail | 0 | 0 | 2 | 0 | 2 |
| Telegram | 0 | 0 | 2 | 0 | 2 |
| Total | 4 | 14 | 119 | 217 | 354 |

Parmi les 217 messages à vérifier, 216 avaient un score insuffisant ou des indices d’urgence contradictoires et un message avait un contenu partiel.

## Brouillons Gmail

Le 15 décembre 2026, les **69 tests automatisés** ont réussi sous Windows. Le scénario de relecture a vérifié la création d’un seul brouillon par message, l’accès du propriétaire, l’enregistrement des modifications et la validation de la version exacte. Aucun enregistrement d’envoi n’a été créé dans ce scénario.

Sur ce PC, Qwen2.5 1.5B quantifié Q4_K_M a produit un brouillon sur un exemple français synthétique en environ 19 secondes. Le premier passage sur l’historique Gmail a terminé six travaux et créé un brouillon de réponse à relire. La page de relecture locale a répondu en HTTP `200`.

## Rappels Gmail

Le 16 décembre 2026, les **74 tests automatisés** ont réussi. Les tests des rappels couvrent les heures de réunion, les dates limites sans heure, les dates ambiguës, l’isolation des comptes et la reprise sans doublon. L’API a été vérifiée pour la confirmation, l’annulation et le classement d’un rappel comme traité.

Sur l’historique réel, 335 travaux de détection ont été terminés. Une date limite a été programmée. Les trois réunions et deux dates limites restantes attendaient une confirmation. La page locale des rappels et les processus d’import Gmail et de détection ont été vérifiés après démarrage.

L’envoi mobile a été vérifié sur un nouveau mail de réunion. L’import, la programmation et l’envoi Gmail s’exécutent en arrière-plan. Le rappel est arrivé non lu dans la boîte de réception et l’utilisateur a confirmé la notification dans l’app Gmail sur son téléphone. Les **77 tests automatisés** ont réussi, y compris le traitement d’une réponse fournisseur perdue et la protection contre les envois en double.

## Reprise et validation du point de départ (Prompt 01 — 21 décembre 2026)

Environnement vérifié sous Windows : Python `3.12.10` (`backend/.venv`), FastAPI `0.168.0`, SQLAlchemy `2.0.59`, Alembic `1.20.1`, faster-whisper `1.2.1`, PyAV `18.1.1`, scikit-learn `1.8.0`, pytest `9.2.0`, ruff `0.17.7`, Node.js `v22.20.0`, Docker `29.2.1` (facultatif), Ollama `0.40.14` (daemon arrêté lors du contrôle). Ressources mesurées : 7,41 Go RAM utilisables, 6,1 Go libres sur `C:`. Aucun binaire Tesseract OCR détecté.

| Vérification | Commande | Résultat | Nature | Limites |
|---|---|---|---|---|
| Scan secrets dans les sources | Script Python sur 124 fichiers source/texte (hors `.local/`, `.venv/`, caches, binaires) | **PASS** (0 motif de secret détecté) | Réel (statique) | `.local/` volontairement non lu ; exclu par `.gitignore` |
| Lint Ruff (avant correction) | `.\.venv\Scripts\ruff.exe check app migrations scripts tests` (depuis `backend`) | **FAIL** (5 erreurs : `I001` et `RUF100` dans `scripts/download_model.py` et `scripts/transcribe_file.py`) | Réel | — |
| Lint Ruff (après correction) | `.\.venv\Scripts\ruff.exe check app migrations scripts tests` (depuis `backend`) | **PASS** (`All checks passed!`) | Réel | — |
| Suite backend Pytest | `.\.venv\Scripts\python.exe -m pytest -q tests` (depuis `backend`) | **PASS** (**77 passed** en ~70 s) | Réel + mocks fournisseurs | Connecteurs externes simulés en tests unitaires |
| Tests Node Apps Script | `node --test cloud/gmail_reminders/Code.test.cjs` | **PASS** (1/1 en ~0,5 s) | Simulé (Gmail Apps Script mocké) | Exécution Google Apps Script réelle non déclenchée |
| Migrations `0001`→`0007` + sauvegarde/restauration isolée | `.\DEV_TEST_WINDOWS.cmd backup-test` (via `manage_data.py upgrade` & `backup`) | **PASS** (`alembic_version=0007`, 22 tables, `integrity_check=ok`, `foreign_key_check=[]`, restauration lue avec succès) | Réel (base fictive temporaire isolée) | Base réelle `.local/smartnotify.sqlite3` jamais modifiée ni lue |
| API locale démo sur loopback | `serve_local.py --demo --port 18011` + sondes HTTP locales | **PASS** : `/api/v1/health` (`200`), `/api/v1/auth/login` (`200`), `/api/v1/messages` (`200`, 3 items ; `401` sans jeton), détail message (`200`), `/sources`, `/tasks`, `/reminders`, `/drafts`, `/gmail-reminders` (`200`), `/brouillons` & `/rappels` (`200`), `/auth/logout` (`204`) | Réel (loopback `127.0.0.1`, données démo fictives) | Aucun accès externe ni worker de compte réel démarré |
| Lanceur unique dev/test | `.\DEV_TEST_WINDOWS.cmd check` | **PASS** (Ruff + 77 Pytest + 1 Node test) | Réel + simulé | Pas de frontend React présent à tester |

## Fiabilisation des rappels Gmail cloud (Prompt 02 — 21 décembre 2026)

| Vérification | Commande | Résultat | Nature | Limites |
|---|---|---|---|---|
| Lint Ruff (backend) | `.\.venv\Scripts\ruff.exe check app migrations scripts tests` (via `DEV_TEST_WINDOWS.cmd check`) | **PASS** (`All checks passed!`) | Réel | — |
| Suite backend complète Pytest (incl. `test_gmail_reminder_sync.py`, migration aller-retour `0001`→`0008`→`base`, tests croisés Python/Node) | `.\.venv\Scripts\python.exe -m pytest -q tests` (via `DEV_TEST_WINDOWS.cmd check`) | **PASS** (**83 passed**) | Réel (DB/API/migrations) + simulé (transport cloud & Gmail Apps Script via Node VM sur horloge figée) | Aucun déclencheur Google Apps Script réel activé ; canal privé Google live à activer lors d'un pilote autorisé |
| Tests Node Apps Script étendus (10 scénarios : réconciliation versionnée, tombstones, rejeu stale, annulation après livraison `sent`, déduplication `X-SmartNotify-Delivery-Key`, parité AR/FR/EN, `unknown`, pause) | `node --test cloud/gmail_reminders/Code.test.cjs` | **PASS** (1/1) | Simulé (Gmail Apps Script mocké) | Exécution Google réelle non déclenchée ; noter que les tables TZDB (`tzdata 2026.6` vs ICU Node) peuvent diverger d'1 h sur `Africa/Casablanca` selon la version de table |
| Migrations `0001`→`0008` + sauvegarde/restauration isolée | `.\DEV_TEST_WINDOWS.cmd backup-test` | **PASS** (`version=0008`, `integrity=ok`, `foreign_keys=ok`, utilisateur `demo`, 3 messages) | Réel (base fictive isolée) | Base réelle `.local/smartnotify.sqlite3` non modifiée |

## Collecte multicanale unifiée et API connecteurs (Prompt 03 — 21 décembre 2026)

| Vérification | Commande | Résultat | Nature | Limites |
|---|---|---|---|---|
| Lint Ruff (backend) | `.\.venv\Scripts\ruff.exe check app migrations scripts tests` (via `DEV_TEST_WINDOWS.cmd check`) | **PASS** (`All checks passed!`) | Réel | — |
| Suite backend complète Pytest (incl. `test_multichannel_pipeline.py` : WhatsApp signé texte/audio/doc/image + média expiré 404 + texte tardif respectant priorité manuelle, Telegram bot texte/doc + vocal en attente non final, `GmailWebOAuthService` PKCE/state, API `/sources/status`, `/pause`, `/resume`, `/revoke` + isolation propriétaire `404`) | `.\.venv\Scripts\python.exe -m pytest -q tests` (via `DEV_TEST_WINDOWS.cmd check`) | **PASS** (**87 passed**) | Réel (DB/API/pipeline) + simulé (Meta Cloud API, Telegram Bot API, Google OAuth token endpoint) | Pilote Meta WhatsApp Business réel et OAuth web réel non activés sans accord/credentials externes |
| Tests Node Apps Script | `node --test cloud/gmail_reminders/Code.test.cjs` | **PASS** (1/1) | Simulé | — |

## Moteur d'analyse multimodale des fichiers (Prompt 04 — 21 décembre 2026)

| Vérification | Commande | Résultat | Nature | Limites |
|---|---|---|---|---|
| Lint Ruff (backend) | `.\.venv\Scripts\ruff.exe check app migrations scripts tests` (via `DEV_TEST_WINDOWS.cmd check`) | **PASS** (`All checks passed!`) | Réel | — |
| Suite backend complète Pytest (incl. `test_file_extraction.py` : PDF natif réel `pypdf`, PDF protégé/corrompu, image sans Tesseract → `ocr_binary_unavailable`, OCR simulé FR/EN/AR + CER/WER `0.0` sur corpus synthétique limité, audio réutilisant `WhisperService` sans retranscription Telegram, sécurité magic/MIME/exécutables/archives/taille, prompt injection sans `SendRequest`, ownership `404`, préservation texte original, reprocessing idempotent, média expiré, migration aller-retour `0001`↔`0009`) | `.\.venv\Scripts\python.exe -m pytest -q tests` (via `DEV_TEST_WINDOWS.cmd check`) | **PASS** (**92 passed**) | Réel (PDF `pypdf`, `Pillow`, DB/API/migrations) + simulé (OCR injecté, Whisper injecté, média distant expiré) | Binaire `tesseract` non installé sur ce PC (prérequis documenté dans `docs/FILE_EXTRACTION.md`) ; CER/WER mesuré sur corpus synthétique limité |
| Migrations `0001`→`0009` + sauvegarde/restauration isolée | `.\DEV_TEST_WINDOWS.cmd backup-test` | **PASS** (`version=0009`, `integrity=ok`, `foreign_keys=ok`) | Réel (base fictive isolée) | Base réelle `.local/smartnotify.sqlite3` non modifiée |
| Tests Node Apps Script | `node --test cloud/gmail_reminders/Code.test.cjs` | **PASS** (1/1) | Simulé | — |

## Classification enrichie et personnalisation opt-in (Prompt 05 — 21 décembre 2026)

| Vérification | Commande | Résultat | Nature | Limites |
|---|---|---|---|---|
| Évaluation baseline synthétique (FR/EN/AR/Darija + Gmail/Telegram/WhatsApp) | `.\backend\.venv\Scripts\python.exe -X utf8 backend\scripts\classify_history.py --evaluate` | **PASS** (`25/25`, `p1_recall=1.0`, `p1_false_negatives=0`, `4` review attendus) | Réel (jeu synthétique réservé) | Ne mesure pas l'accuracy réelle sur messages privés non étiquetés |
| Lint Ruff (backend) | `.\.venv\Scripts\ruff.exe check app migrations scripts tests` (via `DEV_TEST_WINDOWS.cmd check`) | **PASS** (`All checks passed!`) | Réel | — |
| Suite backend complète Pytest (incl. `test_personalization.py` : évaluation étendue, sérialisation JSON sans pickle, règles mots-clés + conflit P1→`review`, VIP CRUD + ownership `404`, opt-out, seuil insuffisant, entraînement opt-in + promotion, isolation stricte user A/B, reclassification sélective sans écrasement manuel, rollback, fallback sur artefact corrompu) | `.\.venv\Scripts\python.exe -m pytest -q tests` (via `DEV_TEST_WINDOWS.cmd check`) | **PASS** (**95 passed**) | Réel (DB/API/ML local) | Corpus synthétique limité ; aucune donnée privée utilisée |
| Tests Node Apps Script | `node --test cloud/gmail_reminders/Code.test.cjs` | **PASS** (1/1) | Simulé | — |

## Recette finale V1 — Prompts 06 à 12 (21 décembre 2026)

| Vérification | Commande | Résultat | Nature | Limites |
|---|---|---|---|---|
| Lint Ruff (backend complet) | `.\.venv\Scripts\ruff.exe check app migrations scripts tests` (via `DEV_TEST_WINDOWS.cmd check`) | **PASS** (`All checks passed!`) | Réel | — |
| Suite backend complète Pytest (incl. `test_assistant_multichannel.py` et `test_pwa_push_and_security.py`) | `.\.venv\Scripts\python.exe -m pytest -q tests` (via `DEV_TEST_WINDOWS.cmd check`) | **PASS** (**100 passed en 42,35 s**) | Réel (DB/API/PDF/ML/sécurité) + simulé (Ollama, Meta, Google, Web Push) | Services externes non activés sans accord |
| Tests Node Apps Script | `node --test cloud/gmail_reminders/Code.test.cjs` | **PASS** (1/1) | Simulé | — |
| Frontend React/TS/Vite/PWA | `npm run typecheck`, `npm run test`, `npm run build` (depuis `frontend/`) | **PASS** (0 erreur TS, **4/4 Vitest**, build Vite production) | Réel (build + tests unitaires) | Recette physique iPhone Safari HTTPS en attente d'hébergement |
| Benchmark local Windows 8 Go (100 messages + PDF + image + WAV) | `.\backend\.venv\Scripts\python.exe -X utf8 backend\scripts\benchmark_local.py` | **PASS** : ingest 100 msgs `929,2 ms`, classify 100 msgs `2568,8 ms`, PDF `2,2 ms`, RSS `150,16 → 161,25 MiB` | Réel (Windows 8 Go CPU, base isolée) | OCR `unsupported` (binaire `tesseract` absent) |

## Consolidation pré-production P0/P1 (21 décembre 2026)

| Vérification | Commande | Résultat | Nature | Limites |
|---|---|---|---|---|
| Lint Ruff (backend complet) | `.\DEV_TEST_WINDOWS.cmd check` | **PASS** (`All checks passed!`) | Réel | — |
| Suite backend complète Pytest (incl. `test_preprod_consolidation.py` : prod guard, MFA login + anti-rejeu + recovery single-use, rétention worker, OAuth web PKCE/state, superviseur multicanal, `piece_1`, `VapidPushTransport`, `HttpCloudSyncTransport`) | `.\DEV_TEST_WINDOWS.cmd check` | **PASS** (**106 passed en 52,46 s**) | Réel (DB/API/sécurité/ML) + mocks HTTP fournisseurs | Docker daemon & services externes non déclenchés en live |
| Tests Node Apps Script | `.\DEV_TEST_WINDOWS.cmd check` | **PASS** (`1/1`, `421,7 ms`) | Simulé | — |
| Migration `0009` + Backup/Restore isolé | `.\DEV_TEST_WINDOWS.cmd backup-test` | **PASS** (`version=0009`, `integrity=ok`, `foreign_keys=ok`) | Réel (base isolée) | `.local/` non modifié |
| Frontend React/TS/Vite/PWA | `npm run typecheck`, `npm run test`, `npm run build` | **PASS** (`0` erreur TS, **5/5 Vitest** incl. rendu React SSR, build Vite OK) | Réel | Recette iPhone Safari HTTPS en attente d’hébergement |

## Boîte de réception unifiée & Tâches/Rappels multi-sources (24 décembre 2026)

| Vérification | Commande | Résultat | Nature | Limites |
|---|---|---|---|---|
| Lint Ruff (backend complet) | `.\DEV_TEST_WINDOWS.cmd check` | **PASS** (`All checks passed!`) | Réel | — |
| Suite backend complète Pytest (incl. `test_inbox_and_unified_tasks.py` : filtres combinés avant pagination, persistance lu/non lu/traité après réouverture DB, migration `0010` aller-retour, tâches unifiées multi-sources sans doublon, report sans doublon de rappel, garde autorité cloud `409`, export `.ics`) | `.\DEV_TEST_WINDOWS.cmd check` | **PASS** (**108 passed en 129,37 s**) | Réel (DB/API/migrations) + mocks fournisseurs | — |
| Tests Node Apps Script | `.\DEV_TEST_WINDOWS.cmd check` | **PASS** (`1/1`, `901,4 ms`) | Simulé | — |
| Migration `0010` + Backup/Restore isolé | `.\DEV_TEST_WINDOWS.cmd backup-test` | **PASS** (`version=0010`, `integrity=ok`, `foreign_keys=ok`, 3 messages) | Réel (base isolée) | `.local/` non modifié |
| Frontend React/TS/Vite | `npm run typecheck`, `npm run test`, `npm run build` | **PASS** (`0` erreur TS, **5/5 Vitest**, build Vite production `dist/assets/index-*.js` `257,09 kB`) | Réel | — |
