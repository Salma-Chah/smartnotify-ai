# Connecteurs de l’historique SmartNotify AI

| Source | Collecte et pièces jointes | État vérifié |
| --- | --- | --- |
| Telegram | Vocaux, textes et médias (documents/photos) envoyés au bot dans le chat privé associé uniquement. Audio et transcription Whisper conservés dans l’historique. | Bot réel vérifié pour les vocaux ; textes et médias autorisés validés en simulation. Aucun accès aux autres conversations privées (TDLib hors MVP). |
| Gmail | Messages de la boîte de réception en lecture seule. Contenu MIME, fil Gmail et téléchargement des pièces jointes par le propriétaire. | Autorisation Google et premier import vérifiés sur un compte réel. Les pièces jointes ont été testées en simulation. |
| LinkedIn via Gmail | Notifications de message privé, de demande de connexion, d’invitation acceptée, d’actualité et d’alerte emploi. Aperçu de message repris lorsqu’il est explicitement indiqué dans le courriel. | Alertes emploi importées dans l’historique principal. Avis de message, invitations et acceptations réels rejoués dans un historique de test isolé. |
| WhatsApp Business | Messages et médias entrants du compte Business configuré. Téléchargement d’un média sur demande tant que Meta le fournit. | Webhook signé et Graph simulés. L’essai réel nécessite un compte Business, un numéro éligible et une URL HTTPS dédiée. |

```mermaid
flowchart LR
    G[API Gmail] --> GM[Import incrémental]
    GM --> LN[Notifications LinkedIn authentifiées]
    T[Bot Telegram] --> TW[Audio et Whisper local]
    W[Meta Cloud API] --> WH[Webhook signé]
    GM --> H[(Historique SQLite chiffré)]
    LN --> H
    TW --> H
    WH --> H
    H --> A[API locale du compte propriétaire]
```

## Associer Gmail sur Windows

1. Dans Google Cloud, active l’API Gmail, configure l’écran de consentement et crée un client OAuth de type **Application de bureau**. Si l’application Google est en mode test, ajoute le compte Gmail comme utilisateur de test. Télécharge le fichier JSON dans un dossier privé. [Guide OAuth de Google](https://developers.google.com/identity/protocols/oauth2/native-app)
2. Dans PowerShell, lance la commande ci-dessous et identifie-toi avec ton compte local SmartNotify. Le navigateur ouvre le consentement Google. Sélectionne le compte Gmail indiqué dans la commande.

```powershell
.\DEMARRER_GMAIL_WINDOWS.cmd connect --credentials "C:\chemin-prive\client_secret.json" --email "adresse@gmail.com"
```

La première passe remonte sur les 14 derniers jours. Le lanceur vérifie ensuite la boîte de réception toutes les deux minutes tant qu’il tourne. Le curseur et les jetons chiffrés permettent de reprendre après fermeture. Si le curseur Google a expiré, SmartNotify repart au plus tard la veille de la dernière synchronisation réussie. La révocation arrête également la collecte LinkedIn de cette source. Les messages déjà archivés restent consultables.

```powershell
.\DEMARRER_GMAIL_WINDOWS.cmd status
.\DEMARRER_GMAIL_WINDOWS.cmd sync --watch
.\DEMARRER_GMAIL_WINDOWS.cmd disconnect --source ID_AFFICHE_PAR_STATUS
```

Pour lancer la synchronisation en arrière-plan avec un compte Gmail déjà associé, utilise `DEMARRER_GMAIL_WINDOWS.cmd sync --watch --owner smartnotify`. Le connecteur réutilise l’autorisation du coffre local. Lorsque `DEMARRER_CLASSIFICATION_WINDOWS.cmd --watch` tourne aussi, les nouveaux mails sont classés à leur arrivée dans l’historique.

La synchronisation utilise `gmail.readonly`, une redirection locale avec PKCE et la vérification de l’adresse Google. L’envoi depuis la page Brouillons demande séparément `gmail.send` et la permission d’identifier le compte Google. Cette autorisation est chiffrée et rattachée à la source Gmail. Les limites d’import et de téléchargement sont appliquées côté SmartNotify. [Permissions Gmail](https://developers.google.com/workspace/gmail/api/auth/scopes) · [Synchronisation Gmail](https://developers.google.com/workspace/gmail/api/guides/sync)

### Synchronisation Gmail avec le PC éteint

Un projet Apps Script lié à un classeur Google Sheets privé importe et classe les mails de la boîte de réception à partir de son activation. L’onglet **Historique Gmail** conserve le texte importé, la priorité et le lien du mail. Les pièces jointes restent dans Gmail. L’onglet **Synchronisation** affiche le dernier passage et le nombre de mails archivés. Le déclencheur s’exécute toutes les cinq minutes dans Google et reprend à partir du dernier curseur enregistré. [Déclencheurs Apps Script](https://developers.google.com/apps-script/guides/triggers/installable)

1. Exécuter `backend\.venv\Scripts\python.exe -X utf8 backend\scripts\prepare_gmail_sync_cloud.py` sur le PC déjà associé. Le dossier privé `.local/gmail-sync-cloud` regroupe le script et le manifeste préparés.
2. Créer un classeur Google Sheets privé dans ce compte. Ouvrir **Extensions → Apps Script** et copier `Code.txt` dans `Code.gs`. Dans les paramètres du projet, afficher le manifeste et copier `appsscript.txt` dans `appsscript.json`.
3. Enregistrer, puis exécuter `installerSynchronisationSmartNotify` et autoriser la lecture de Gmail, l’écriture dans ce classeur et le déclencheur. Après réception d’un nouveau mail, vérifier la ligne créée par `synchroniserGmailSmartNotify` lors d’un passage automatique.

Le modèle cloud reprend les paramètres du classifieur TF-IDF et régression logistique de SmartNotify. Relancer la préparation du script après une mise à jour du modèle. L’historique Windows se resynchronise depuis Gmail lorsque ses lanceurs redémarrent. Sur Windows, le classement continue d’appliquer les préférences VIP et les corrections manuelles du compte local.

## Notifications LinkedIn et Telegram

- LinkedIn dépend de l’autorisation Gmail. Le connecteur vérifie les résultats d’authentification de Gmail et l’alignement DKIM et DMARC avec le domaine LinkedIn. Il classe les contacts ou entreprises configurés comme VIP en P1 lorsque le nom correspond. Une notification sans aperçu explicite affiche un contenu indisponible dans l’historique. Le texte complet du message privé reste dans LinkedIn. [Format des résultats d’authentification](https://www.rfc-editor.org/rfc/rfc8601.html)
- Telegram utilise le bot dédié, avec le lanceur `DEMARRER_TELEGRAM_WINDOWS.cmd` et la commande `/lier`. `/delier` arrête la collecte. Le jeton et l’association concernent le chat avec le bot. L’accès aux autres conversations exigerait une session utilisateur distincte et les autorisations correspondantes. [Bot API Telegram](https://core.telegram.org/bots/api#getting-updates) · [TDLib](https://core.telegram.org/tdlib)

## WhatsApp Business

Le webhook `GET` et `POST /api/v1/webhooks/whatsapp` nécessite une configuration Meta. Un pilote réel peut utiliser un numéro de test Meta. Il lui faut une URL HTTPS pour recevoir les notifications d’une application abonnée à `messages`. [Démarrage WhatsApp Cloud API](https://developers.facebook.com/documentation/business-messaging/whatsapp/get-started) · [Webhooks Meta](https://developers.facebook.com/docs/graph-api/webhooks/getting-started)

Depuis la racine du projet, démarre le service local dédié après avoir fourni les variables du tableau. Il écoute sur `127.0.0.1:8002` et présente uniquement le webhook. Lors du pilote, le point d’entrée HTTPS doit diriger ce chemin vers ce service.

```powershell
.\backend\.venv\Scripts\python.exe .\backend\scripts\serve_whatsapp.py
```

| Variable | Valeur attendue |
| --- | --- |
| `SMARTNOTIFY_WA_OWNER` | Nom d’un compte SmartNotify local existant |
| `SMARTNOTIFY_WA_BUSINESS_ID` | Identifiant du compte WhatsApp Business (WABA) |
| `SMARTNOTIFY_WA_PHONE_ID` | Identifiant Meta du numéro Business |
| `SMARTNOTIFY_WA_APP_SECRET` | Secret de l’application Meta qui signe les notifications |
| `SMARTNOTIFY_WA_VERIFY_TOKEN` | Secret choisi pour le défi de configuration du webhook |
| `SMARTNOTIFY_WA_GRAPH_VERSION` | Version activée dans l’application Meta, nécessaire pour les médias |
| `SMARTNOTIFY_WA_MEDIA_TOKEN` | Jeton Meta facultatif pour télécharger les médias du numéro autorisé |

Le serveur compare le jeton de vérification au moment du défi Meta et contrôle `X-Hub-Signature-256` sur le corps brut de chaque notification. Les identifiants du compte et du numéro sont imposés par la configuration locale. SQLite assure la déduplication même après redémarrage. La révocation s’effectue en désabonnant le webhook chez Meta et en retirant les variables du processus.

L’historique garde la référence chiffrée des médias WhatsApp. Leur téléchargement requiert une session SmartNotify propriétaire et un jeton Meta valide. Le connecteur demande une URL temporaire pour le numéro autorisé et contrôle le domaine, la taille et l’empreinte. Les fichiers sont servis comme pièces jointes génériques. La limite est de 10 Mio. Meta expire les références de médias entrants après sept jours. L’envoi futur dépendra des autorisations Business, de la fenêtre de service et des modèles approuvés. [Médias WhatsApp](https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/media) · [Modèles WhatsApp](https://developers.facebook.com/docs/graph-api/reference/whats-app-business-account/message_templates)

### Procédure pilote WhatsApp Business (numéro de test Meta, sans activation automatique)

> Aucune configuration Meta réelle n’est créée sans accord explicite. WhatsApp Web, QR de session personnelle, scraping ou lecture des notifications iOS sont strictement exclus. Vérifier la documentation officielle Meta Cloud API au moment du pilote.

1. Créer ou utiliser une application Meta développeur dotée du produit **WhatsApp Business Cloud API** et d’un **numéro de test Meta** (ou numéro professionnel éligible).
2. Exposer le service dédié `backend/scripts/serve_whatsapp.py` (`127.0.0.1:8002`) derrière un reverse proxy **HTTPS** public ne routant **que** `/api/v1/webhooks/whatsapp`.
3. Fournir dans l’environnement du processus (jamais dans Git) : `SMARTNOTIFY_WA_OWNER`, `SMARTNOTIFY_WA_BUSINESS_ID`, `SMARTNOTIFY_WA_PHONE_ID`, `SMARTNOTIFY_WA_APP_SECRET`, `SMARTNOTIFY_WA_VERIFY_TOKEN`, `SMARTNOTIFY_WA_GRAPH_VERSION` et `SMARTNOTIFY_WA_MEDIA_TOKEN`.
4. Dans Meta App Dashboard → WhatsApp → Configuration, enregistrer l’URL HTTPS et le `VERIFY_TOKEN`, puis s’abonner uniquement au champ `messages`.
5. Vérifier la réception d’un message texte de test dans l’historique local et son classement automatique par le worker (`DEMARRER_CLASSIFICATION_WINDOWS.cmd`).

## Statut et contrôle des connecteurs (API authentifiée)

Les routes suivantes (protégées par session Bearer propriétaire, `404` pour un autre compte) préparent l’interface mobile/PWA :

- `GET /api/v1/sources/status` et `GET /api/v1/sources/{source_id}/status` : état (`connected`, `paused`, `auth_required`, `degraded`, `unpaired`), `last_sync_at`, `lag_seconds`, `last_error`, `pending_jobs`, `failed_jobs`, `message_count` et `capabilities`.
- `POST /api/v1/sources/{source_id}/pause` / `resume` : suspend ou reprend une source (refus `409` si Gmail non autorisé ou Telegram non associé).
- `POST /api/v1/sources/{source_id}/revoke` : désactive la source et efface les jetons locaux (Gmail + source LinkedIn associée) ou l’association Telegram sans supprimer l’historique archivé.

## Rejouer les simulations

Depuis `backend`, les tests utilisent une base temporaire, des comptes fictifs et des réponses HTTP simulées. Ils peuvent tourner sans jeton et sans joindre les services externes.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_gmail.py tests/test_whatsapp.py tests/test_telegram_history.py
```
