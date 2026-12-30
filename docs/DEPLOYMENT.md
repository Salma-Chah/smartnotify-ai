# Guide de Déploiement Hébergé et Migration depuis Windows

> **Statut :** Prêt au déploiement (`docker-compose.yml`, `Dockerfile.backend`, `Dockerfile.frontend`, `deploy/Caddyfile`, `backend/scripts/migrate_snapshot.py`). **Aucun déploiement ni achat effectué sans autorisation explicite.**

## 1. Options d'hébergement compatibles (24/7, sans mise en veille)
> Un hébergement gratuit qui s'endort ne convient pas aux webhooks WhatsApp, rappels planifiés et Web Push 24/7. Vérifier les tarifs officiels au moment du choix.

| Option | Profil recommandé | Avantages | Limites |
|---|---|---|---|
| **Option A (Recommandée) : VPS Linux dédié** (ex. Hetzner Cloud / Scaleway / OVH, 4 Go–8 Go RAM, 2–4 vCPU, volume durable) | Docker Compose (`proxy` + `api` + `worker` + SQLite sur volume persistant + Ollama privé optionnel) | Coût prévisible, 24/7 sans mise en veille, même origine HTTPS via Caddy, pas de refactor DB immédiat | Maintenance OS/mises à jour sécurité à assurer |
| **Option B : PaaS conteneurisé** (ex. Fly.io / Render / Railway avec volume ou PostgreSQL managé) | Conteneurs `api` + `worker` + front statique HTTPS | Déploiement Git rapide, TLS managé | Coût RAM plus élevé si LLM/Whisper embarqués ; nécessite adaptateur Postgres si multi-instances |

**Estimation mémoire observée (non contractuelle) :** API + classification + extraction PDF consomment ~160 MiB RSS (mesuré sur Windows). Prévoir ~1,5–2 Go RAM supplémentaires pour Whisper `tiny`/`small` ou Qwen2.5 1.5B Q4 (exécutés **un à la fois** via `model_slot`).

## 2. Déploiement portable (`docker-compose.yml`)
1. Générer `SMARTNOTIFY_DATA_KEYS` (Fernet) et `SMARTNOTIFY_API_KEY` (≥ 24 caractères) dans un gestionnaire de secrets runtime (jamais dans Git).
2. Remplacer `:80` dans `deploy/Caddyfile` par le domaine HTTPS (ex. `smartnotify.mondomaine.fr`).
3. Lancer `docker compose up -d --build` (ne jamais publier Ollama ni le volume `/data` vers Internet).

## 3. Migration depuis Windows vers le serveur hébergé
1. **Snapshot propre (sans logs, `.venv`, backups ni JSON OAuth) :**
   ```powershell
   .\backend\.venv\Scripts\python.exe -X utf8 backend\scripts\migrate_snapshot.py C:\chemin-prive\migration-snapshot.sqlite3
   ```
2. Transférer le snapshot chiffré sur le volume `/data/smartnotify.sqlite3` et la clé `SMARTNOTIFY_DATA_KEYS` par un canal séparé sûr (jamais en ligne de commande ni log).
3. **Bascule des rappels cloud (Apps Script → serveur unique) :** exécuter `mettreRappelsSmartNotifyEnPause` dans Apps Script, vérifier l'absence de trigger actif, puis laisser `worker` (`supervisor.py`) devenir l'unique planificateur/livreur.
4. **Reconnexion OAuth & sources :** réautoriser Gmail en OAuth Web HTTPS, associer le bot Telegram (`/lier`), configurer le webhook Meta WhatsApp Business si souhaité, et installer la PWA sur iPhone.
