# Backend local et historique

L’étape 2 ajoute une base SQLite migrée avec Alembic et une API FastAPI versionnée. Les messages, transcriptions, brouillons, tâches et rappels sont rattachés au compte authentifié. Le lanceur Telegram enregistre automatiquement l’audio original et sa transcription après association du chat privé.

Les imports Gmail, LinkedIn via Gmail et WhatsApp Business utilisent le même historique. Leur configuration et les états vérifiés sont décrits dans le [guide des connecteurs](CONNECTEURS.md).

## Essai avec des données fictives

Depuis PowerShell, à la racine du projet :

```powershell
.\DEMARRER_API_WINDOWS.cmd --demo
```

Ouvre la [documentation OpenAPI locale](http://127.0.0.1:8000/docs). Dans `POST /api/v1/auth/login`, utilise `demo` et `smartnotify-demo-local`. Copie la valeur `access_token` dans le bouton **Authorize**, puis appelle `GET /api/v1/messages`. Le détail du vocal indique les identifiants de brouillons. Consulte ensuite `GET /api/v1/tasks` et `GET /api/v1/reminders` pour voir la suite du parcours. La base et la clé de cette démo sont temporaires et isolées du stockage personnel.

## Historique persistant

Sous Windows, démarre `DEMARRER_TELEGRAM_WINDOWS.cmd` pour initialiser l’historique. Le lanceur crée la clé chiffrée par le profil Windows dans `%LOCALAPPDATA%\SmartNotifyAI\history-key.dpapi`. Le compte local `smartnotify` est créé à la première utilisation lorsque la base est vide. Le bot et l’API normale partagent `.local/smartnotify.sqlite3`. La démo continue à utiliser une base temporaire. Le jeton BotFather sert uniquement à la connexion du bot et doit être saisi de nouveau au démarrage. [Protection DPAPI de Windows](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata)

### Retrouver un vocal

Dans l’API normale, connecte-toi via `POST /api/v1/auth/login` avec ton compte SmartNotify, puis autorise le jeton de session dans **Authorize**. Consulte `GET /api/v1/messages?kind=voice`. Le détail de chaque vocal contient `content` pour la transcription et `voice` pour le fichier original. L’endpoint `GET /api/v1/messages/{id}/audio` permet de télécharger le vocal avec la même authentification.

Le bot enregistre d’abord le fichier chiffré, puis ajoute la transcription au même message. Une note déjà reçue est reconnue par son bot, son chat et son identifiant Telegram. Un enregistrement en attente de transcription est repris depuis la base au prochain démarrage. `/delier` arrête les nouvelles importations. Les vocaux déjà présents dans la base restent accessibles au compte propriétaire. [Identifiants et réception des messages Telegram](https://core.telegram.org/bots/api#message)

### Configuration avec une clé fournie séparément

1. Génère une clé Fernet dans un terminal local avec la commande ci-dessous et conserve-la séparément de la base. Fournis-la dans `SMARTNOTIFY_DATA_KEYS` au bot et au processus qui démarre le backend.
2. Choisis le fichier SQLite à l’aide de `SMARTNOTIFY_DB_PATH`. Le chemin par défaut est `.local/smartnotify.sqlite3` dans le projet.
3. Crée un compte, puis lance l’API dans le même environnement. Le mot de passe est saisi dans une invite masquée. Le compte possède une source **Saisie locale**.

```powershell
.\backend\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
$env:SMARTNOTIFY_DATA_KEYS = Read-Host -MaskInput 'Cle historique SmartNotify'
.\backend\.venv\Scripts\python.exe .\backend\scripts\manage_data.py create-user moncompte
.\DEMARRER_API_WINDOWS.cmd
```

Les commandes Windows fonctionnent avec PowerShell 7. Les clés et mots de passe restent en dehors du dépôt. Les sessions de l’API sont des jetons opaques de huit heures. `POST /api/v1/auth/rotate` remplace une session active et `POST /api/v1/auth/logout` la révoque. Les mots de passe sont hachés avec Argon2id et seuls les condensats des jetons sont enregistrés. Les mots de passe se conforment aux [paramètres Argon2id d’OWASP](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html#argon2id).

## Contrat API

| Opération | Route |
|---|---|
| Créer, faire tourner ou fermer une session | `POST /api/v1/auth/login`, `/auth/rotate`, `/auth/logout` |
| Consulter l’historique et ses éléments liés | `GET /api/v1/messages`, `GET /api/v1/messages/{id}` |
| Télécharger un vocal original | `GET /api/v1/messages/{id}/audio` |
| Télécharger une pièce jointe Gmail ou un média WhatsApp Business encore disponible | `GET /api/v1/messages/{id}/attachments/{attachment_id}/download` |
| Importer un message ou un texte transcrit | `POST /api/v1/messages` |
| Changer la priorité et enregistrer une correction | `PATCH /api/v1/messages/{id}/priority`, `POST /api/v1/feedback` |
| Consulter les sources, tâches et rappels | `GET /api/v1/sources`, `/api/v1/tasks`, `/api/v1/reminders` |
| Consulter et gérer les rappels déduits des mails Gmail | `GET /api/v1/gmail-reminders`, `PATCH /api/v1/gmail-reminders/{id}`, `POST /api/v1/gmail-reminders/{id}/cancel` et `/dismiss` |
| Lister, consulter, modifier ou valider un brouillon Gmail | `GET /api/v1/drafts`, `GET` et `PATCH /api/v1/drafts/{id}`, `POST /api/v1/drafts/{id}/approve` |
| Vérifier le destinataire, autoriser et confirmer l’envoi Gmail | `GET /api/v1/drafts/{id}/send`, `POST /api/v1/drafts/{id}/authorize-send`, `POST /api/v1/drafts/{id}/send` |
| Transcrire un fichier audio | `POST /api/v1/transcriptions` avec la clé locale `X-API-Key` |

Les listes acceptent `limit` et `offset`. L’historique accepte les filtres `source_id`, `priority`, `kind` et `content_state`. Les ressources d’un autre compte renvoient `404`. Pour un message déjà importé, le même couple source et identifiant distant rend l’import idempotent. Une nouvelle charge utile sur le même identifiant produit un `409`.

Pour importer une transcription, appelle `GET /api/v1/sources` et utilise l’identifiant de **Saisie locale** dans cette requête fictive :

```json
{
  "source_id": "REMPLACER_PAR_ID_DE_LA_SOURCE",
  "remote_id": "exemple-vocal-001",
  "kind": "voice",
  "content": "La réunion est prévue demain à 9 h.",
  "transcription_language": "fr"
}
```

## Schéma relationnel

```mermaid
erDiagram
    USERS ||--o{ AUTH_SESSIONS : ouvre
    USERS ||--o{ CONNECTED_SOURCES : possede
    USERS ||--o{ MESSAGES : possede
    USERS ||--o{ PREFERENCES : configure
    USERS ||--o{ VIP_CONTACTS : designe
    USERS ||--o{ VIP_COMPANIES : designe
    USERS ||--o{ AUDIT_EVENTS : declenche
    CONNECTED_SOURCES ||--o{ MESSAGES : fournit
    CONNECTED_SOURCES ||--o| TELEGRAM_BINDINGS : associe
    CONNECTED_SOURCES ||--o| GMAIL_SYNC_STATES : synchronise
    MESSAGES ||--o{ ATTACHMENTS : reference
    MESSAGES ||--o| IMPORTED_MESSAGE_INFO : decrit
    MESSAGES ||--o| VOICE_RECORDINGS : archive
    MESSAGES ||--o{ CLASSIFICATIONS : recoit
    MESSAGES ||--o{ DRAFT_RESPONSES : motive
    MESSAGES ||--o{ TASKS : motive
    MESSAGES ||--o{ FEEDBACK : recoit
    MESSAGES ||--o{ PROCESSING_JOBS : planifie
    TASKS ||--o{ REMINDERS : planifie
    DRAFT_RESPONSES ||--o{ SEND_REQUESTS : prepare
    CONNECTED_SOURCES ||--o{ SEND_REQUESTS : cible
```

Les clés étrangères des ressources imbriquées incluent le propriétaire. Les relations SQLite sont vérifiées sur chaque connexion. Les contenus, titres privés, brouillons et notes sont chiffrés avec Fernet. La base conserve en clair les identifiants techniques, états, horodatages et catégories utiles aux requêtes. Pour les pièces jointes Gmail et les médias WhatsApp, l’historique conserve les métadonnées et récupère les fichiers auprès du fournisseur à la demande. [SQLite avec SQLAlchemy](https://docs.sqlalchemy.org/en/20/dialects/sqlite.html#foreign-key-support) · [Fernet](https://cryptography.io/en/latest/fernet/)

## États et maintenance

| Ressource | États |
|---|---|
| Contenu | `content_available`, `partial`, `missing` |
| Priorité | `P1`, `P2`, `P3`, `review` |
| Brouillon | `generated`, `edited`, `saved`, `approved`, `cancelled` |
| Demande d’envoi préparée pour une étape ultérieure | `approved`, `sending`, `sent`, `failed`, `unknown`, `cancelled` |
| Travail en file | `pending`, `running`, `retry`, `done`, `failed` |

Le client fournit la version lue lorsqu’il édite un brouillon. Deux écritures concurrentes sur cette version ne peuvent réussir ensemble. La table des demandes d’envoi enregistre le compte source, la conversation, le destinataire, la version du brouillon et le contenu approuvé au moment de la confirmation. La file réserve les travaux atomiquement avec un jeton et une échéance de réservation. Les reprises sont bornées.

### Classification locale des messages

Le lanceur `DEMARRER_CLASSIFICATION_WINDOWS.cmd` traite les messages archivés du compte `smartnotify`. L’option `--owner` sélectionne un autre compte local. Avec `--watch`, le processus traite aussi les nouveaux messages pendant son exécution. Le modèle TF-IDF et régression logistique tourne localement et utilise les exemples synthétiques du projet. Il s’applique à Gmail, aux transcriptions Telegram, aux notifications LinkedIn et aux imports manuels. Les règles VIP utilisent les contacts et les sociétés du compte.

`GET /api/v1/messages?priority=P1` filtre l’historique par priorité. Les autres valeurs sont `P2`, `P3` et `review`. `GET /api/v1/messages/{id}` donne la priorité proposée, l’urgence, l’action détectée, le score du modèle, le motif et la langue détectée. Les priorités corrigées manuellement sont conservées. Pour rejouer l’évaluation synthétique, utilise `DEMARRER_CLASSIFICATION_WINDOWS.cmd --evaluate`.

### Brouillons Gmail

Lance `DEMARRER_BROUILLONS_WINDOWS.cmd --watch` avec Ollama et le modèle local `qwen2.5:1.5b` installés. Le générateur examine les mails importés depuis les dernières 24 heures et les nouvelles arrivées. Il prépare des réponses lorsque le classement détecte une réponse attendue, qu’un expéditeur peut être identifié et que le texte est disponible. La file est persistante et le brouillon chiffré est rattaché au mail d’origine. Whisper et le générateur partagent une réservation locale pour exécuter un seul traitement lourd à la fois.

Avec `DEMARRER_API_WINDOWS.cmd` en cours d’exécution, ouvre [Brouillons Gmail](http://127.0.0.1:8000/brouillons) et connecte-toi au compte SmartNotify. Choisis un brouillon, relis le mail d’origine et enregistre tes modifications avant de valider. La validation locale fige la version relue dans l’historique. Avant l’envoi, **Modifier le brouillon validé** rouvre le texte et demande une nouvelle validation après modification.

Pour un brouillon validé, autorise l’envoi dans Google à la première utilisation. Vérifie le destinataire et le compte affichés, puis clique sur **Envoyer via Gmail** pour envoyer la version validée dans la conversation d’origine. Le statut **Envoyé** indique que Gmail a accepté le message. Si l’issue reste incertaine, la page demande de vérifier le dossier des messages envoyés et aucun renvoi automatique n’est déclenché.

### Rappels Gmail

`DEMARRER_RAPPELS_WINDOWS.cmd --watch` examine les mails Gmail archivés et surveille les nouvelles arrivées. Le premier passage traite les mails reçus sur les 14 derniers jours. Les dates et heures de la page [Rappels Gmail](http://127.0.0.1:8000/rappels) s’affichent dans le fuseau de Casablanca. Le bouton **Lire le mail d’origine** permet de vérifier une date avant de la confirmer ou de la modifier.

Une réunion avec une heure claire déclenche un rappel 30 minutes avant. Une échéance avec une heure déclenche un rappel 24 heures avant. Pour une date limite sans heure, l’alerte est programmée la veille à 9 h. Quand le délai de préavis est déjà entamé et l’événement encore à venir, le rappel devient disponible dès la détection. Les dates ambiguës attendent une confirmation. La page affiche les rappels à traiter et peut déclencher une notification du navigateur après consentement, pendant qu’elle reste ouverte. [Notifications du navigateur](https://developer.mozilla.org/en-US/docs/Web/API/Notifications_API/Using_the_Notifications_API)

Pour recevoir les rappels avec la page fermée, active l’option téléphone dans **Rappels Gmail**, ou lance `DEMARRER_RAPPELS_WINDOWS.cmd --watch --enable-mobile`. Le processus local envoie chaque rappel à l’adresse du compte Gmail auquel le mail d’origine appartient. L’option est conservée dans le compte et peut être mise en pause sur la page. L’envoi utilise l’autorisation Gmail déjà associée. Le PC, le processus de rappels et la connexion Internet doivent être actifs. L’affichage sur téléphone dépend des notifications de l’application Gmail pour ce compte. [Notifications Gmail](https://support.google.com/mail/answer/1075549)

#### Rappels avec le PC éteint

Le dossier `cloud/gmail_reminders` contient le traitement Google Apps Script qui tourne dans le compte Gmail toutes les cinq minutes. `backend/scripts/prepare_gmail_cloud.py` prépare un dossier privé avec les rappels déjà programmés et un guide d’installation. Le script Google utilise la lecture seule et l’envoi Gmail. Il adresse chaque rappel au compte associé. Seules les dates suffisamment claires sont planifiées.

L’activation nécessite d’exécuter `installerRappelsSmartNotify` une fois dans Google et d’accorder les autorisations affichées. Le lanceur local `prepare_gmail_cloud.py --watch-activation` surveille le mail de confirmation pendant trente minutes, puis bascule l'autorité vers le cloud (`cloud`) en gardant l’envoi mobile du PC désactivé. L’envoi cloud commence dix minutes après l’installation. Tant qu'aucun canal privé authentifié n'est vérifié, les modifications/annulations locales sont explicitement bloquées (`409`) pour éviter toute désynchronisation silencieuse ; avec un canal authentifié (validé en simulation), l'outbox persistant (`reminder_sync_outbox`) propage les modifications et tombstones versionnés et ne passe à `synced` qu'après ACK. Voir le guide détaillé [Rappels Gmail cloud](GMAIL_REMINDERS_CLOUD.md). [Déclencheurs Apps Script](https://developers.google.com/apps-script/guides/triggers/installable)

### Maintenance

- `manage_data.py upgrade` applique les migrations. La commande normale de démarrage les applique aussi lorsque l’historique est configuré.
- `manage_data.py backup CHEMIN` produit une copie SQLite cohérente et vérifie son intégrité. Elle refuse d’écraser une destination existante. Vérifie une restauration sur un chemin SQLite distinct avec la clé correspondante et garde la copie hors du backend en cours d’exécution. [API de sauvegarde SQLite](https://www.sqlite.org/backup.html)
- `manage_data.py rotate-keys` rechiffre les contenus en transaction. Arrête les écritures, fournis les clés dans l’ordre `nouvelle,ancienne`, exécute la rotation puis redémarre avec la nouvelle clé. Conserve la clé des sauvegardes anciennes séparément pendant leur rétention. [Rotation MultiFernet](https://cryptography.io/en/latest/fernet/#cryptography.fernet.MultiFernet)
- `manage_data.py purge-audit --days 30` supprime les événements techniques anciens, les sessions expirées depuis cette période et les compteurs de limitation correspondants.

L’API tourne sur `127.0.0.1`. Les contrôles de production tels que TLS côté hébergement, MFA, quotas distribués, politiques de rétention par compte et audit de déploiement restent à préparer.
