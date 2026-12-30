# PROMPT 02 — Backend, données, sécurité et API REST

Tu es un développeur backend senior Python/FastAPI spécialisé en modélisation de données et sécurité. **Continue le dépôt SmartNotify AI existant** après l'étape 1. Lis `README.md`, `docs/PROJECT_CONTEXT.md`, `docs/PROGRESS.md`, puis inspecte le code ; ne réinitialise pas le projet.

## Objectif

Créer la couche de données et les API versionnées permettant de recevoir, conserver, consulter, prioriser et suivre des messages, des brouillons, des tâches et des demandes d'envoi. Le projet vise Gmail, Telegram, WhatsApp Business et LinkedIn via notifications Gmail (Instagram exclu). **Envoi autonome IA strictement interdit ; confirmation utilisateur obligatoire avant envoi futur.**

## Travaux à implémenter

1. Concevoir le modèle relationnel SQLAlchemy avec : `users`, `connected_sources`, `messages`, `attachments`, `classifications`, `draft_responses`, `tasks`, `reminders`, `preferences`, `vip_contacts`, `vip_companies`, `feedback`, `processing_jobs`, `audit_events`, `send_requests`.
2. Définir types, clés étrangères, contraintes, index utiles, timestamps UTC, source/remote_id pour déduplication, état `content_available`/`partial`/`missing`, lien conversation et ownership utilisateur.
3. Mettre en place SQLite en développement, migrations Alembic, transactions courtes, WAL si adapté, stratégie simple de sauvegarde et gestion des pièces jointes par chemin sécurisé.
4. Implémenter authentification de l'utilisateur pour le MVP (approche adaptée au déploiement futur) : hachage de mot de passe si nécessaire, sessions ou tokens, rotation/révocation, rate limiting approprié, vérification stricte du propriétaire sur chaque ressource.
5. Ajouter schémas Pydantic, couches service/repository et validation cohérente des entrées.
6. Créer les routes versionnées avec pagination/filtres :
   - `GET /api/v1/messages`, `GET /api/v1/messages/{id}`;
   - `GET /api/v1/sources`, `GET /api/v1/tasks`, `GET /api/v1/reminders`;
   - `GET /api/v1/drafts/{id}`, `PATCH /api/v1/drafts/{id}`;
   - `PATCH /api/v1/messages/{id}/priority`, `POST /api/v1/feedback`.
7. Préparer le modèle d'état des brouillons et demandes d'envoi (`generated`, `edited`, `saved`, `approved`, `sending`, `sent`, `failed`, `unknown`, `cancelled`) ; une approbation sera liée à la version exacte, au compte, à la conversation et au destinataire. **Aucune route d'envoi réelle à cette étape.**
8. Créer `processing_jobs` persistant : `pending`, `running`, `retry`, `done`, `failed` ; retry borné, reprise après crash, réservations atomiques/idempotentes.
9. Créer un jeu de données **fictives** pour une démonstration de flux messages → classifications → brouillons → rappels ; isoler des vrais comptes.
10. Documenter l'API via OpenAPI, créer diagramme Mermaid ER et catalogue des états.
11. Logger les erreurs techniques sans contenu privé, token ni pièces jointes.

## Tests et acceptation

Tester migrations aller/retour, contraintes relationnelles, doublons, pagination, validation, authentification, accès inter-utilisateurs interdit, modification de brouillon, feedback et reprise de jobs. Exécuter Pytest et rapporter **les vrais résultats**. Vérifier que les endpoints ne permettent **aucun envoi**.

## Livrables

Code, migrations, fixtures fictives, tests, schéma relationnel, documentation d'API et `docs/PROGRESS.md` mis à jour avec blocages éventuels. **Ne pas commencer l'étape 3.**
