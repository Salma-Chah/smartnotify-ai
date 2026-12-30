# Release Checklist & Recette Finale V1 — SmartNotify AI

**Date de recette :** 21 décembre 2026  
**Verdict :**
- **V1 Code, tests automatisés & simulations locales :** **GO**
- **Mise en production publique / pilote iPhone 24/7 :** **NO-GO tant que les prérequis externes ci-dessous ne sont pas activés par l'utilisateur**

---

## 1. Matrice de recette finale

| Domaine | Statut | Preuve vérifiée |
|---|---|---|
| Base de données & migrations `0001`→`0009` + rollback + backup/restore | **RÉEL VÉRIFIÉ** | `DEV_TEST_WINDOWS.cmd backup-test`, `test_migration_upgrade_downgrade_and_no_schema_drift` |
| Auth, Argon2id, sessions révocables, MFA TOTP, production guard, purge confirmée, anti-IDOR | **RÉEL VÉRIFIÉ** | `test_history.py`, `test_pwa_push_and_security.py` |
| Rappels Gmail cloud (autorité unique, outbox, tombstones, parité Python/Node horloge figée) | **SIMULÉ VÉRIFIÉ** | `test_gmail_reminder_sync.py`, `cloud/gmail_reminders/Code.test.cjs` |
| Connecteurs Gmail, LinkedIn via Gmail, Telegram bot (vocal/texte/média), WhatsApp Business (webhook signé) | **RÉEL PARTIEL + SIMULÉ VÉRIFIÉ** | `test_gmail.py`, `test_telegram*.py`, `test_whatsapp.py`, `test_multichannel_pipeline.py` |
| Extraction multimodale (PDF natif réel `pypdf`, images `Pillow`, audio `WhisperService`, `/ingest/share`, anti-injection) | **RÉEL (PDF/images) + SIMULÉ (OCR/audio)** | `test_file_extraction.py` (`ocr_binary_unavailable` vérifié sans `tesseract`) |
| Classificateur FR/EN/AR/Darija + personnalisation opt-in JSON sans pickle + rollback | **RÉEL VÉRIFIÉ (jeu synthétique)** | `classify_history.py --evaluate` (`25/25`, 0 FN P1), `test_personalization.py` |
| Brouillons multicanaux Qwen (zéro envoi autonome), tâches & export `.ics` | **SIMULÉ VÉRIFIÉ** | `test_assistant_multichannel.py`, `test_gmail_drafts.py` |
| Frontend React + TypeScript strict + Vite + PWA (manifest, `sw.js` sans cache `/api/`) | **RÉEL VÉRIFIÉ (build + tests)** | `frontend`: `npm run typecheck`, `npm run test`, `npm run build` |
| Web Push (SSRF bloqué, outbox idempotent, notification écran verrouillé minimale) | **SIMULÉ VÉRIFIÉ** | `test_pwa_push_and_security.py` |
| Benchmark local Windows 8 Go (100 messages + PDF + image + WAV) | **RÉEL VÉRIFIÉ** | `benchmark_local.py` : ingest 929 ms, classify 2569 ms, PDF 2,2 ms, RSS 150→161 MiB |
| CI/CD & Docker (`ci.yml`, `Dockerfile.*`, `docker-compose.yml`, `deploy/Caddyfile`) | **PRÊT (non déployé)** | Fichiers versionnés, non publiés sans accord |

---

## 2. Actions manuelles externes restantes pour passer en production réelle
1. **Git / dépôt distant :** initialiser Git (`git init`) si souhaité et vérifier `git status` (`.local/`, `.venv/`, `node_modules/`, `*.sqlite3*` ignorés).
2. **Hébergement 24/7 + domaine HTTPS :** choisir un VPS/PaaS, configurer `deploy/Caddyfile` avec le domaine réel et injecter `SMARTNOTIFY_DATA_KEYS` + `SMARTNOTIFY_API_KEY` + clés VAPID.
3. **Google Cloud OAuth Web :** enregistrer l'URL de callback HTTPS et valider les scopes (`gmail.readonly`, `gmail.send` séparé).
4. **Pilote Meta WhatsApp Business (facultatif) :** configurer un numéro test Meta et pointer le webhook HTTPS vers `/api/v1/webhooks/whatsapp`.
5. **OCR réel (facultatif) :** installer `tesseract` avec `fra`, `eng`, `ara`.
6. **Recette physique iPhone :** installer la PWA depuis Safari iOS 16.4+ sur le domaine HTTPS et tester l'import Raccourci + notification Push.
