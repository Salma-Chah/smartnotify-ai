# PROMPT 07 — Recette, sécurité, déploiement et documentation finale

Tu es un architecte logiciel/QA/security senior. L'objectif est de finaliser **SmartNotify AI** à partir du dépôt existant après les étapes 1 à 6. Avant toute modification, inspecte toutes les sources, tests, configurations et `docs/PROGRESS.md` ; distingue ce qui est réel, simulé et bloqué par permissions API.

## Rappel produit

Sources : **Gmail**, **Telegram**, **WhatsApp Business**, **LinkedIn (notifications Gmail partielles)**. Instagram exclu. User final **seulement smartphone Android/iOS**, pas de liaison à PC. Backend et IA hébergés pour disponibilité indépendamment du PC de développement. Développement initial Windows **8 Go RAM CPU**. **Réponse IA toujours modifiable ; envoi uniquement après confirmation humaine de la version exacte, jamais par l'agent.**

## Audit et recette fonctionnelle

1. Vérifier les parcours de collecte, déduplication, synchronisation/reconnexion, contenu partiel, classement P1/P2/P3/« À vérifier », VIP LinkedIn, feedback et personnalisation.
2. Vérifier lecture PDF/image OCR/audio **seulement lorsque les pièces jointes sont accessibles** ; gérer les erreurs sans inventer d'analyse.
3. Vérifier génération de brouillon, modification, régénération, sauvegarde, approbation, confirmation destinataire, envoi API autorisé et journal des statuts.
4. Tester les limites LinkedIn : si notification Gmail sans texte, alerte événementielle seulement ; aucun DM inventé ni envoi direct.
5. Tester les actions/extractions de dates, rappels confirmés, fuseaux, rappels annulés et hors-ligne.
6. Tester interface mobile/PWA : Chrome Android, Safari iOS, petites dimensions, navigation clavier, accessibilité et feedback erreurs.

## Sécurité (indispensable avant envoi réel)

7. Auditer OAuth, scopes de lecture/envoi séparés, tokens, secrets, gestion des sessions, authentification, ACL/ownership, CSRF/CORS, HTTPS et limites d'upload.
8. Tester uploads malveillants, injection prompt dans emails/PDF, fuite de secrets, logs contenant des données personnelles, requêtes non authentifiées et webhooks falsifiés/rejoués.
9. Tester autorisation d'envoi : aucune route/action autonome IA ; confirmation humaine **liée au texte exact, destinataire, compte et durée de validité**. Révoquer l'approbation après toute modification.
10. Tester double clic/idempotence, réponses API en timeout, état d'envoi `unknown` et **absence de retry aveugle** ; vérifier l'historique d'envoi.
11. Définir politique de rétention, suppression des données, chiffrement du transport et au repos, sauvegardes/restauration testées, conformité et consentement par source.

## Tests performances et fiabilité

12. Tester 100 messages synthétiques, traitement multi-source simultané, un PDF de plusieurs pages, une image, un vocal court, génération brouillon, interruption worker et reprise après redémarrage.
13. Mesurer latences, mémoire et CPU **réels** sur Windows 8 Go si possible ; pas de résultat fictif. Réduire concurrence et utiliser la file de jobs si saturation.
14. Mesurer classification par classe/langue, rappel de P1, fausses alertes et taux « À vérifier » ; ne pas annoncer de performance non démontrée.

## Déploiement (après accord explicite)

15. Proposer une architecture hébergée sécurisée : frontend PWA, FastAPI, worker, base persistante adaptée, stockage fichiers, scheduler, réception HTTPS de webhooks et service Push.
16. Documenter les coûts, quotas, risques et dépendances ; **ne pas acheter, déployer en production ni publier de vrais secrets sans accord explicite**.
17. Configurer domaine/HTTPS, secrets, backups, monitoring, webhook public authentifié, CORS, taux limite et observabilité seulement si les ressources et permissions sont disponibles.
18. Tester réception et envoi sur comptes de test consentis, après validation du parcours de confirmation ; sinon documenter simulation et blocages.
19. Ne pas affirmer que toutes les fonctionnalités marchent sur iPhone si une source n'est pas accessible ; mentionner clairement les limites APIs/iOS, WhatsApp Business et LinkedIn.

## Documentation et livrables finaux

20. Produire README d'installation/exécution, guide utilisateur, configuration sources, schémas d'architecture (collecte, traitement, communication frontend/backend/DB, ERD, MLOps, envoi confirmé, rappels et déploiement), OpenAPI, guide de sécurité et guide de support.
21. Mettre à jour le cahier des charges : il doit refléter la **nouvelle règle de validation et envoi contrôlé**, et non l'ancienne interdiction de toute fonctionnalité d'envoi.
22. Mettre à jour `docs/PROJECT_CONTEXT.md` et `docs/PROGRESS.md`, avec statut par exigence (réel / simulé / bloqué / non implémenté), preuves/tests, défauts ouverts et roadmap V2.
23. Donner une synthèse finale des tests exécutés, limites connues, risques résiduels et critères non atteints.

**Critère final :** application utilisable par un utilisateur depuis son téléphone, sources connectées dans les limites vérifiées, IA ne pouvant pas envoyer seule, utilisateur autorisant explicitement tout envoi. Ne jamais inventer ni cacher un résultat manquant.
