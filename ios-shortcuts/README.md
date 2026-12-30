# SmartNotify AI — Import volontaire depuis iPhone (Raccourci iOS)

> **Principe de confidentialité :** SmartNotify AI ne lit jamais automatiquement les notifications privées d'iOS ni les conversations personnelles WhatsApp/Instagram. L'import depuis iPhone passe uniquement par une **action explicite de l'utilisateur** (feuille de partage iOS ou upload dans la future PWA).

## Parcours cible (lorsque le backend est accessible en HTTPS)

1. Depuis une application exposant le partage (Mail, Fichiers, Photos, Notes, etc.), sélectionner le texte ou le fichier (PDF, image PNG/JPEG/WEBP, audio compatible ou `.txt`, max. 10 Mio).
2. Choisir **Partager → Raccourci « Envoyer à SmartNotify »**.
3. Le Raccourci iOS envoie une requête **`POST https://<votre-backend>/api/v1/ingest/share`** en `multipart/form-data` avec :
   - En-tête `Authorization: Bearer <votre_jeton_de_session>` (jamais partagé ni stocké en clair dans Git).
   - Champs optionnels : `subject`, `text`, `file`.
4. Le backend vérifie le propriétaire, la taille (≤ 10 Mio), le type réel (magic bytes), chiffre le contenu au repos, enfile `extract_media` / `classify_message` et rend le résultat consultable dans SmartNotify sans jamais déclencher d'envoi automatique.

## Limites connues
- En mode développement local (`127.0.0.1:8000`), le PC n'est pas joignable depuis Internet ; le Raccourci iOS nécessite le backend hébergé en HTTPS (préparé aux prompts suivants).
- Les archives (`.zip`, `.rar`, `.7z`), exécutables et PDF protégés par mot de passe sont refusés par sécurité.
