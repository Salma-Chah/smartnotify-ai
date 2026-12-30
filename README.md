# SmartNotify AI — Whisper MVP · installation Windows en un clic

Ce projet **Python + FastAPI + faster-whisper** transcrit des messages vocaux sur Windows, avec un modèle prévu pour **CPU, 8 Go de RAM et INT8**. Il accepte les fichiers locaux et les vocaux envoyés dans une conversation privée associée à un bot Telegram dédié.

## Démarrer sur Windows (une action nécessaire)

1. Décompresser le ZIP.
2. Double-cliquer sur **`INSTALLER_WINDOWS.cmd`** (Python **3.11 ou 3.12** 64 bits doit être installé).
3. L'installeur prépare `backend/.venv`, installe les dépendances, exécute les tests automatisés, charge `tiny` et lance un test de transcription avec une voix synthétique Windows. Le premier téléchargement des dépendances et du modèle nécessite Internet.
4. Lire **`docs/LOCAL_RUN_STATUS.md`**, généré automatiquement : un résultat réellement vérifié sera indiqué, ou bien la raison de l'échec.

**Pour transcrire un vrai vocal** : glisser le fichier audio `.ogg/.mp3/.wav/.m4a/.opus/.flac/.webm` sur `TRANSCRIRE_VOCAL_WINDOWS.cmd`. Le programme ne téléverse pas ce fichier vers un service tiers ; il l'analyse sur le PC après téléchargement du modèle.

**Pour démarrer l'API locale FastAPI** : double-cliquer sur `DEMARRER_API_WINDOWS.cmd`. Elle reste accessible uniquement sur `127.0.0.1:8000`, affiche une clé temporaire dans le terminal, et s'arrête avec Ctrl+C. **Ne pas la publier sur Internet en l'état.**

**Pour essayer l’historique** : lance `.\DEMARRER_API_WINDOWS.cmd --demo` dans PowerShell. Le compte `demo` utilise le mot de passe fictif `smartnotify-demo-local`. Le [guide du backend](docs/BACKEND.md) décrit l’API, la démo et la création d’une base persistante.

Le modèle initial est le tiny multilingue, avec reconnaissance du français, de l'anglais et de l'arabe. La qualité du darija reste à évaluer.

## Transcrire un vocal envoyé au bot Telegram

1. Crée un bot dédié avec `/newbot` dans [BotFather](https://t.me/BotFather). Garde le jeton dans la fenêtre locale du projet.
2. Ouvre `DEMARRER_TELEGRAM_WINDOWS.cmd` et colle le jeton dans l’invite masquée. La fenêtre affiche ensuite le lien du bot et une commande `/lier` à usage unique.
3. À la première utilisation de l’historique, crée le mot de passe local du compte `smartnotify` ou identifie-toi avec ton compte SmartNotify existant. Envoie ensuite la commande `/lier` dans le chat privé du bot.
4. Enregistre ton propre vocal dans ce chat. SmartNotify AI conserve l’audio et la transcription dans la base chiffrée et affiche le texte dans la fenêtre Windows. L’association est conservée lors du redémarrage. Saisis de nouveau le jeton BotFather pour relancer le connecteur.
5. Ouvre l’API normale avec `DEMARRER_API_WINDOWS.cmd` pour retrouver le vocal et la transcription. `/delier` arrête l’archivage de ce chat jusqu’à une nouvelle association.

Le connecteur Telegram utilise Whisper `small` en français par défaut. Pour laisser Whisper détecter la langue, lance `DEMARRER_TELEGRAM_WINDOWS.cmd --language auto`. Les options `--language en` et `--language ar` fixent l'anglais ou l'arabe. Ces trois options utilisent Whisper `base` par défaut.

Le connecteur utilise la [Bot API Telegram](https://core.telegram.org/bots/api#getting-updates). Il archive uniquement les vocaux envoyés directement dans le chat privé associé. La commande `DEMARRER_TELEGRAM_WINDOWS.cmd --no-history` garde le fonctionnement avec affichage dans le terminal. Les détails d’accès et de sauvegarde sont dans le [guide du backend](docs/BACKEND.md).

Pour un lancement automatisé, le processus accepte `SMARTNOTIFY_TELEGRAM_BOT_TOKEN`. `SMARTNOTIFY_TELEGRAM_CHAT_ID` s’applique au mode `--no-history`. L’historique utilise une association effectuée avec `/lier`. Avec `DEMARRER_TELEGRAM_WINDOWS.cmd --check`, tu peux vérifier l’identité du bot sans lire ses messages.

## Classer les messages de l’historique

`DEMARRER_CLASSIFICATION_WINDOWS.cmd` classe les messages déjà archivés pour le compte `smartnotify`. Ajoute `--watch` pour traiter les nouveaux messages tant que le lanceur tourne, ou `--owner NOM` pour sélectionner un autre compte local. La priorité sert à filtrer l’historique. Le détail d’un message indique aussi l’urgence, l’action détectée et le motif du classement.

## Fonctionnalités et limites

| Fonction | Statut |
|---|---|
| Service Python Whisper (CPU INT8) | Code présent |
| API FastAPI locale (clé API) | Code présent |
| Validation format/taille/durée | Code présent |
| Tests automatisés | Transcription, Telegram, migrations, historique local et connecteurs simulés |
| Historique FastAPI et SQLite | Messages et transcriptions importés par API, édition de brouillons, tâches et rappels |
| Transcription avec le modèle tiny | Vérifiée sous Windows sur deux voix synthétiques (français et anglais) |
| Vocaux Telegram | Connecteur pour bot dédié, transcription locale des vocaux reçus dans le chat associé |
| Gmail et LinkedIn via Gmail | Lecture seule et import incrémental testés avec des réponses simulées. Autorisation Google requise pour l’essai réel. |
| WhatsApp Business | Webhook entrant et accès aux médias testés en simulation. Configuration Meta et endpoint HTTPS requis pour l’essai réel. |
| Classification des messages | Modèle local en français, anglais et arabe. Niveaux P1, P2, P3 et À vérifier. |
| Application mobile | Non développée |

Le [guide des connecteurs](docs/CONNECTEURS.md) décrit la configuration, les permissions et les essais reproductibles. Voir également `docs/ENVIRONNEMENT_VERIFIE.md`, `docs/SECURITY_SCOPE.md`, `docs/PROJECT_CONTEXT.md`, et `backend/requirements.txt`.

## Alignement Outils & MLOps

SmartNotify AI implémente l'ensemble de la chaîne MLOps, observabilité et microservices attendue pour le projet (Python, Pandas, scikit-learn, Poetry, pytest, Pandera, MLflow Tracking & Model Registry, DVC, FastAPI + SQLite + clé API, Docker Compose, GitHub Actions, Evidently + PSI/TVD, Prometheus & Grafana, Prefect 3, Kubernetes/kind/Terraform et Feast) :

![Outils utilisés dans notre projet](docs/assets/outils-utilises.jpg)

Consulter la matrice complète de traçabilité, les commandes de vérification et le guide de démonstration dans [docs/OUTILS_ET_CONFORMITE.md](docs/OUTILS_ET_CONFORMITE.md) (ainsi que la vue d'ensemble dans [docs/SMARTNOTIFY_PROJECT_OVERVIEW.md](docs/SMARTNOTIFY_PROJECT_OVERVIEW.md)).
