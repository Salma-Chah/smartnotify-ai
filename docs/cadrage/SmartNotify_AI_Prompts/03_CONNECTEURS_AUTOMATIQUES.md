# PROMPT 03 — Connecteurs automatiques multicanaux

Tu es un ingénieur intégration API expérimenté en OAuth, webhooks, synchronisation et sécurité. Continue SmartNotify AI après validation des étapes 1 et 2. **Lis et inspecte les fichiers existants**, `docs/PROJECT_CONTEXT.md`, `docs/PROGRESS.md` ; ne casse pas les migrations ni les endpoints.

## Contexte, règles et objectif

Collecte automatique **après configuration initiale** pour les sources réellement autorisées : **Gmail**, **Telegram**, **WhatsApp Business**, **LinkedIn via notifications Gmail**. Instagram exclu. L'utilisateur final n'utilise que son téléphone. Aucune obligation de copier/transférer manuellement chaque message. **Pas d'envoi réel pendant cette étape.** La collecte complète WhatsApp personnel ou LinkedIn personnel n'est PAS garantie par les API publiques.

## Architecture exigée

1. Définir une interface `MessageConnector` (ou ports/adapters) : `connect/authorize`, `sync_messages`, `normalize`, `fetch_authorized_attachment`, `health_check`, `disconnect`, avec capacités propres à chaque source et erreurs typées.
2. Normaliser tous les messages en schéma commun avec `source`, `remote_id`, `thread_id`, `sender`, `received_at`, `text`, `content_state`, pièces jointes, permissions effectives et lien d'origine si disponible.
3. Déduplication robuste, sauvegarde du curseur de synchronisation, traitement idempotent, queue, backoff, gestion des quotas/expiration, journal sans données personnelles.
4. Stratégie de secrets : coffre local/OS en développement et secret manager adapté en hébergement ; aucun token en clair dans Git.

## Connecteur A — Gmail (priorité 1, à terminer d'abord)

- OAuth Google avec périmètre de lecture minimum, vérification d'identité, `state` anti-CSRF, stockage protégé du refresh token.
- Synchronisation périodique incrémentale, pagination, gestion threads, MIME, métadonnées, pièces jointes autorisées.
- Gestion erreurs 401/403/429, ré-autorisation, quotas, déduplication.
- Ne pas activer `gmail.send` pour l'instant ; documenter la permission distincte nécessaire à l'étape 5.
- Tests unitaires avec mocks et test réel **seulement si compte et accord disponibles**.

## Connecteur B — LinkedIn via Gmail (priorité 2)

- Identifier de façon fiable les vrais emails de notification LinkedIn (ne pas se fier au seul `From` affiché sans validation).
- Distinguer message privé signalé, demande de connexion, actualité/promotion.
- Extraire **uniquement** expéditeur, sujet, entreprise et lien réellement présents.
- Appliquer règles VIP et importance événementielle (une demande de connexion ordinaire n'est pas forcément urgente ; recruteur/VIP peut être P1).
- Si l'email dit seulement « vous avez un message », marquer **contenu inconnu** : pas de lecture du DM, pas de brouillon contextualisé inventé, pas d'envoi direct LinkedIn.

## Connecteur C — Telegram (priorité 3)

- Étudier/implémenter TDLib (client authentifié) dans un composant indépendant si la session et les conditions d'utilisation permettent le cas d'usage.
- Accéder seulement aux conversations et médias autorisés ; gérer session, authentification et révocation de façon sûre.
- Ne pas confondre bot Telegram et client utilisateur ; exposer clairement la différence.
- Proposer un simulateur fidèle quand la configuration réelle est indisponible.

## Connecteur D — WhatsApp Business (priorité 4)

- Utiliser uniquement **Meta WhatsApp Business Platform / Cloud API** avec compte/numéro éligible.
- Mettre en place webhook HTTPS, vérification de signature, challenge et contrôles anti-rejeu, traitement des événements reçus.
- Télécharger uniquement les médias autorisés et gérer expirations/liens temporaires.
- Documenter les restrictions d'envoi (fenêtre de service, modèles, droits) pour l'étape 5 ; ne pas lire des WhatsApp personnels.
- Fournir un simulateur webhook lorsque l'accès Meta n'est pas configuré.

## Validation et livrables

- Tester indépendamment chaque connecteur avec fixtures/mocks, webhooks falsifiés, doublons, expiration token, réseau absent, fichier indisponible.
- Ne jamais indiquer « connecté/fonctionnel » sans vraie preuve de connexion ; distinguer `réel`, `mock`, `bloqué par approbation externe`.
- Produire tableau de capacités par source, diagramme des flux, instructions de configuration OAuth/webhook et documentation d'environnement sans secrets.
- Démontrer un message normalisé correctement stocké dans SQLite pour chaque source simulée ou réelle.
- Mettre à jour `docs/PROGRESS.md`. **Ne pas commencer l'étape 4.**
