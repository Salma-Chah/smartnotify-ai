# Rappels Gmail cloud — Fiabilisation, bascule et migration future

> **Statut d'architecture :** Google Apps Script (`cloud/gmail_reminders/`) est une **solution de transition dédiée à Gmail** permettant de recevoir des rappels quand le PC Windows est éteint. Il ne constitue pas la base principale de la future PWA (qui reposera sur un backend et un scheduler hébergés).

---

## 1. Garanties d'autorité unique et de livraison sans doublon

### Identifiant stable, version monotone et clé de livraison
- **`stable_id` :** empreinte SHA-256 (32 hex) de `(user_id, source_id, remote_message_id, kind, occurrence)`. Indépendant du sujet du mail.
- **`version` :** entier monotone (`>= 1`) incrémenté à chaque modification de date, annulation ou traitement.
- **`delivery_key` :** `"{stable_id}:v{version}"`, transmis dans l'en-tête MIME `X-SmartNotify-Delivery-Key` des rappels envoyés (local et cloud) pour dédupliquer sans dépendre du texte du sujet.
- **Tombstones versionnés :** une annulation produit un enregistrement `operation="cancel", tombstone=true` de version `N+1`. Un ancien export ou un rejeu de version `< N+1` ne peut ni ressusciter un rappel annulé ni écraser un nouvel horaire.

### Machine d'états d'autorité (`GET /api/v1/gmail-reminders/authority`)
Un seul livreur peut être actif à un instant donné :

| État d'autorité | Livreur local (`deliver_due`) | Livreur cloud (Apps Script) | Éditions locales |
|---|---|---|---|
| `local` (défaut) | Autorisé (si option mobile active) | Arrêté / en pause | Autorisées |
| `handover_to_cloud` | **Suspendu immédiatement** | En cours d'activation (fenêtre de garde 10 min) | **Bloquées (`409`)** |
| `cloud` (`sync_channel_ready=false`) | **Désactivé** | Actif (autorité) | **Bloquées (`409`)** tant qu'aucun canal authentifié n'est vérifié |
| `cloud` (`sync_channel_ready=true`) | **Désactivé** | Actif (autorité) | Autorisées → mise en file `reminder_sync_outbox` (`sync_state=pending_sync`), passage à `synced` **uniquement après ACK** |
| `handover_to_local` | **Désactivé** jusqu'à confirmation de pause cloud | En cours de pause | **Bloquées (`409`)** |
| `suspended` | **Désactivé** | À vérifier / mettre en pause | **Bloquées (`409`)** |

### Cas limites protégés
- **Envoi en cours (`sending`) ou résultat incertain (`unknown`) :** la date reste verrouillée (`409`) et aucun renvoi automatique aveugle n'est effectué.
- **Annulation après livraison (`sent`) :** l'état livré (`sent`) n'est jamais effacé ; l'annulation est journalisée (`gmail.reminder_cancel_after_delivery`).
- **Modification concurrente :** `PATCH /api/v1/gmail-reminders/{id}` accepte `expected_version` et rejette tout conflit de version (`409`).
- **Parité des dates (`Africa/Casablanca`) :** Python (`backend/app/reminder_dates.py`) et Apps Script (`cloud/gmail_reminders/Code.gs`) partagent les règles FR/EN/AR (`demain`, `tomorrow`, `غدا`, `بعد غد`, annulations `reporté`/`annulé`/`ملغى`), le rejet des heures ambiguës **et inexistantes** (changements d'heure / Ramadan), et les préavis paramétrables via `GET`/`PATCH /api/v1/gmail-reminders/offsets` (exportés dans `SETUP.offsets`).
- **Absence de boucle d'auto-import :** les mails portant `X-SmartNotify-Reminder: 1`, `X-SmartNotify-Delivery-Key` ou les sujets `Rappel SmartNotify` / `SmartNotify · activation cloud` sont ignorés au scan.

---

## 2. Procédure de pilote manuel sur boîte de test (sans activation automatique)

> Ne pas activer de déclencheur réel sans autorisation explicite. Utiliser en priorité une boîte Gmail de test dédiée.

1. **Préparer l'export privé (PC connecté au compte de test) :**
   ```powershell
   .\backend\.venv\Scripts\python.exe -X utf8 backend\scripts\prepare_gmail_cloud.py --owner smartnotify
   ```
   Cette commande suspend immédiatement l'envoi local (`handover_to_cloud`) et génère `.local/gmail-reminders-cloud/Installation.html`, `Code.gs` et `appsscript.json` (scopes strictement limités à `gmail.readonly`, `gmail.send` et `script.scriptapp` ; aucun webhook public « anyone »).
2. **Installer dans Google Apps Script (compte Gmail de test uniquement) :**
   - Copier `Code.gs` et `appsscript.json` dans un projet Apps Script lié au compte de test.
   - Exécuter `installerRappelsSmartNotify` une fois et accorder les autorisations affichées.
3. **Vérifier l'accusé d'activation côté PC :**
   ```powershell
   .\backend\.venv\Scripts\python.exe -X utf8 backend\scripts\prepare_gmail_cloud.py --owner smartnotify --verify
   ```
   Une fois le mail `SmartNotify · activation cloud <MARKER>` vérifié, l'autorité passe à `cloud` et l'envoi local reste désactivé.
4. **Mettre en pause / revenir au PC local :**
   - Dans Apps Script, exécuter `mettreRappelsSmartNotifyEnPause` (supprime le déclencheur 5 min et efface `enabled`).
   - Une fois la pause confirmée, repasser l'autorité locale (`begin_handover_to_local` → `confirm_local_active`) avant de réactiver éventuellement l'envoi mobile local.
5. **Limitation connue du canal Apps Script en réel :**
   - En l'absence d'un canal privé authentifié actif entre le PC et Apps Script (par ex. registre privé Google autorisé séparément), `sync_channel_ready` reste `false` : toute édition/annulation locale est **explicitement bloquée (`409`)** tant que le cloud est actif afin qu'aucune modification locale ne soit présentée comme synchronisée sans ACK.
   - L'adaptateur de synchronisation dans les tests (`SimulatedCloudTransport` + tests croisés Python/Node) valide le protocole d'outbox, de réconciliation et d'ACK en simulation.

---

## 3. Plan de migration vers le scheduler hébergé (cible PWA)

Lorsque le backend hébergé indépendant du PC sera déployé :
1. **Un seul scheduler serveur** lira directement la base persistante du backend (même schéma `tasks`, `reminders`, `stable_id`, `version`, `delivery_key`) — plus besoin d'outbox vers Apps Script.
2. **Bascule propre :** exécuter `mettreRappelsSmartNotifyEnPause` sur les comptes ayant utilisé Apps Script, vérifier l'absence de déclencheur actif, puis basculer `delivery_authority` vers le scheduler hébergé.
3. **Livraison multi-canaux PWA :** Web Push (avec consentement explicite), export `.ics`, et option mail de secours, avec historique de livraison visible dans l'interface mobile.
