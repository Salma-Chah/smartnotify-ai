# Guide de Sécurité et Matrice des Risques — SmartNotify AI

## 1. Contrôles implémentés et vérifiés
- **Authentification & sessions :** Argon2id (OWASP), sessions opaques révocables, jeton en mémoire uniquement côté frontend (jamais dans `localStorage` ni URL), garde `enforce_production_guard` bloquant mode démo et clés faibles si `SMARTNOTIFY_ENV=production`.
- **MFA TOTP :** `POST /api/v1/auth/mfa/enroll`, `/verify`, `/disable` (RFC 6238 + 6 codes de secours hachés SHA-256).
- **Isolation propriétaire (anti-IDOR) :** toutes les requêtes API filtrent par `user_id` (`404` inter-utilisateur testé sur messages, extractions, sources, VIP, brouillons, rappels).
- **Chiffrement au repos :** Fernet / MultiFernet (`SMARTNOTIFY_DATA_KEYS`) sur contenus, sujets, brouillons, jetons OAuth, blobs d'upload, extractions et modèles ML personnalisés (JSON pur sans `pickle`). Rotation via `manage_data.py rotate-keys`.
- **Sécurité fichiers & anti-injection :** validation magic bytes + extension + MIME, limite 10 Mio / 25 pages / 25 Mpx / 180 s, rejet exécutables/archives/scripts/PDF chiffrés, fichiers temporaires nettoyés, détection d'injection dans les brouillons, zéro outil d'envoi sur le LLM.
- **Webhooks & Web Push :** signature HMAC-SHA256 brute sur WhatsApp Business, protection SSRF sur endpoints Web Push (HTTPS uniquement, blocage IP privées/loopback et domaines hors liste autorisée), notifications écran verrouillé sans contenu privé.
- **Confidentialité & purge :** politique de rétention (`GET/PATCH /api/v1/privacy/retention`), export propriétaire (`GET /api/v1/privacy/export`), purge confirmée avec mot de passe + phrase exacte (`POST /api/v1/privacy/purge`).

## 2. Matrice des risques résiduels avant exposition publique
| Risque | État | Action requise avant production publique |
|---|---|---|
| Exposition TLS/HTTPS & domaine | Prêt en config (`deploy/Caddyfile`, `docker-compose.yml`) | Associer un vrai nom de domaine et vérifier le certificat TLS |
| OAuth Google Web en production | Service PKCE prêt (`GmailWebOAuthService`) | Enregistrer redirect HTTPS dans Google Cloud Console et passer la vérification Google scopes |
| WhatsApp Business réel | Webhook signé testé en simulation | Configurer compte Meta Business + numéro test + URL HTTPS |
| Clés DPAPI Windows | Confinées à Windows local | Sur Linux hébergé, fournir `SMARTNOTIFY_DATA_KEYS` via gestionnaire de secrets (ne jamais exporter DPAPI) |
| Audit dépendances & scans | CI configurée (`.github/workflows/ci.yml`) | Activer GitHub Actions après initialisation et autorisation du dépôt distant |
