# PROMPT 05 — Dashboard mobile, édition, validation humaine et rappels

Tu es un ingénieur frontend/backend senior spécialisé en React/TypeScript, accessibilité, API sécurisées et conception human-in-the-loop. Continue SmartNotify AI après validation des étapes 1 à 4. Inspecte le dépôt et la documentation ; réutilise les composants existants.

## Règles produit

- L'utilisateur final utilise **seulement son smartphone Android ou iPhone**, sans PC connecté à ses messageries.
- Sources : Gmail, Telegram, WhatsApp Business, LinkedIn via notifications email Gmail. Instagram **exclu**.
- L'IA génère des réponses, **l'utilisateur doit pouvoir modifier librement le brouillon** ; il peut sauvegarder, régénérer ou approuver.
- L'IA **n'envoie jamais** ; l'envoi n'est déclenché qu'après confirmation explicite de l'utilisateur sur le texte EXACT, le destinataire et le compte. En cas de modification après approbation, l'approbation doit être invalidée.
- LinkedIn personnel : via Gmail, le contenu des messages privés est souvent absent ; pas de réponse inventée ni envoi API direct.

## 1. Frontend React + TypeScript

Employer Vite, TypeScript strict, Tailwind CSS, shadcn/ui, React Router, TanStack Query et PWA. Créer, avec composants réutilisables :

1. **Dashboard** : nombre de messages P1/P2/P3/« À vérifier », tâches urgentes, connecteurs actifs/erreurs.
2. **Smart Inbox** : liste multicanale, filtres, recherche, statut de collecte, aperçu, pièces jointes disponibles et explication de priorité.
3. **Message Detail** : source, expéditeur, thread, contenu réel/incomplet, pièces jointes, métadonnées.
4. **AI Drafts** : message d'origine et brouillon côte à côte, édition manuelle, versions, régénération, langue/ton, copie, statut non envoyé.
5. **Tasks & Reminders** : actions extraites, date/fuseau, confirmation des ambiguïtés, création/export calendrier ICS, édition/annulation, suivi des notifications.
6. **Connected Sources** : statut OAuth/session/webhook, connexion/révocation, permissions lecture/envoi distinctes.
7. **VIP Contacts & Companies**, **Settings & Privacy**, **Feedback / Model Insights**.

Ajouter états chargement/vide/erreur, responsive mobile, navigation clavier, libellés accessibles et messages clairs lorsque le contenu n'est pas disponible.

## 2. Human-in-the-Loop Response Manager (module critique)

1. États de la réponse : `generated`, `edited`, `saved`, `approved`, `sending`, `sent`, `failed`, `unknown`, `cancelled`.
2. Générer côté serveur un brouillon, mais **aucun envoi** tant que l'utilisateur n'a pas activé l'autorisation spécifique et confirmé par action explicite.
3. UI d'édition libre et sauvegarde des versions ; afficher le **compte émetteur**, le **destinataire**, la **conversation** et la version exacte.
4. Écran de confirmation juste avant envoi, avec revalidation des éléments ; créer `send_request` avec empreinte de version, timestamp, état, idempotency key.
5. Contrôler côté serveur les permissions par source et l'autorisation de l'utilisateur ; un prompt LLM, un webhook ou une tâche planifiée ne peut jamais appeler l'envoi sans une confirmation humaine associée.
6. Éviter doubles clics/envois : verrouillage, idempotence et états transactionnels ; si fournisseur n'a pas confirmé l'envoi, indiquer `unknown` et **ne pas réessayer aveuglément**.
7. Commencer avec un **fournisseur simulé** de l'envoi et des tests d'interface ; activer l'envoi réel **uniquement après accord explicite**, permissions API et critères sécurité validés.
8. APIs d'envoi envisageables : Gmail avec `gmail.send` séparé ; Telegram avec session autorisée ; WhatsApp Business Cloud API sous règles de fenêtre/service et modèles ; **aucun envoi DM LinkedIn personnel**.
9. Journal d'audit des confirmations et statuts **sans exposer** textes sensibles inutilement.

## 3. Gestion des alertes

1. Propositions de rappels pour messages prioritaires, réunions, devoirs, rendez-vous et réponses attendues ; confirmation des dates ambiguës.
2. Scheduler de rappels, fuseau horaire et préférences utilisateur ; Web Push selon support et consentement, export ICS comme alternative.
3. Rendre visible le statut de livraison ; ne pas promettre que les alertes serveur fonctionneront quand l'hébergement est arrêté.
4. Pour LinkedIn sans texte : alerte « un contact VIP vous a écrit » uniquement si la métadonnée est réellement disponible.

## 4. Tests d'acceptation

Tester formulaire éditable, approbation invalidée après modification, mauvais destinataire, permissions absentes, réseau interrompu, doubles clics, envoi `unknown`, messages incomplets, application mobile, PWA, chargement et accessibilité. Tester sans envoi réel en premier. Si l'activation réelle est autorisée, utiliser seulement des comptes de test consentis.

## Livrables

Frontend opérationnel et responsive, API intégrées, parcours d'envoi simulé et éventuellement réel **uniquement après approbation**, rappels, tests E2E/manuel, documentation UX et captures de démonstration fictives. Mise à jour de `docs/PROGRESS.md`. **Ne pas commencer l'étape 6.**
