# PROMPT 07 — Construire le vrai dashboard SmartNotify AI relié au backend

## Contrat d'exécution commun (obligatoire)

Tu travailles directement dans le **dépôt existant SmartNotify AI**, sur le chantier ci-dessous. Agis comme ingénieur senior : inspecte, fais les changements réels, exécute les validations et corrige les erreurs dans la même session jusqu'à atteindre les critères. Ne te limite pas à proposer du code, à expliquer ou à donner un plan. Ne réinitialise pas le dépôt ; respecte les modifications existantes. Lis d'abord les éventuels AGENTS.md, `README.md`, `docs/PROJECT_CONTEXT.md`, `docs/PROGRESS.md`, `docs/TEST_RESULTS.md` et le bilan du prompt précédent. Vérifie les chemins et versions réels : adapte les noms proposés au code existant. N'écrase ni les modifications non commitées ni les données.

**Autonomie :** prends les décisions techniques raisonnables et documente-les, sans demander des validations intermédiaires pour les actions locales non destructives. Si une sous-tâche nécessite une permission fournisseur, un secret, un smartphone, de l'argent, une publication ou un envoi réel, ne l'invente pas et ne contourne rien : fais les autres sous-tâches, prépare un test simulé et une procédure précise, puis signale le blocage à la fin. Ne publie/push/déploie, ne lis de nouvelles données privées, ne transfère de données réelles et n'envoie aucun message de test réel sans autorisation explicite. Aucun secret, contenu privé, base, sauvegarde, fichier .local ou logs sensibles dans Git, les artefacts, les rapports ou la réponse. Utilise des fixtures fictives et une base isolée. Ne teste jamais en modifiant la base réelle.

**Périmètre :** Gmail, Telegram (bot dédié et associé), WhatsApp Business via API officielle, LinkedIn uniquement via notifications Gmail (pas de DM absent inventé) ; import volontaire via iPhone ; Instagram exclu. IA = brouillons modifiables, jamais d'envoi autonome ; Gmail peut envoyer uniquement sur confirmation humaine explicite du texte exact, du destinataire et du compte, avec permission distincte. Pour les autres canaux, copie du brouillon tant qu'un envoi sûr et officiellement permis n'est pas démontré. Les rappels personnels autorisés sont distincts des réponses. PC Windows 8 Go RAM sans GPU ; un job IA lourd à la fois. Cible finale : PWA iPhone/Android, backend hébergé et indépendant du PC. Aucun accès intrusif aux notifications ou conversations privées.

**Fin de chaque chantier :** tests ciblés + régression adaptée (suite backend complète, et frontend/Node si présent) réellement exécutés, correction de tout échec introduit, aucune assertion de succès non vérifiée. Mets à jour `docs/PROGRESS.md`, `docs/PROJECT_CONTEXT.md` si décision et `docs/TEST_RESULTS.md` (date, commandes, résultats, réel/simulé, limites). Crée ou mets à jour `docs/continuation/STATUS.md` avec le numéro, critères PASS/FAIL/BLOQUÉ, fichiers, migrations/rollback, commandes de démarrage et de tests, risques, prochaines dépendances, et `READY_FOR_NEXT_PROMPT: YES/NO` (NO si un défaut empêche une suite sûre ; ne cache pas les blocages externes). Si Git existe, conserve un diff propre et propose un commit local uniquement si le workspace et ses instructions le permettent, jamais un push automatique. Termine par un rapport concis. Ne commence pas le prompt suivant : termine tout ce qui est réalisable dans celui-ci.

## Objectif

Il y a déjà deux pages HTML locales de relecture mais pas de dossier frontend dans l'archive. Crée le frontend dans `frontend/` uniquement s'il n'existe pas déjà à présent. Ne remplace pas FastAPI, ne recode pas les services IA, ne crée pas de faux backend pour masquer les API manquantes.

## Travail à réaliser

1. Init React + TypeScript strict + Vite, Tailwind et composants shadcn/ui utiles, React Router, TanStack Query si compatible. Version Node LTS et lockfile reproductible. Propose un design original moderne, sobre, clair, mobile-first (iPhone petites largeurs), navigation onglets en bas mobile, sidebar desktop, thèmes lisibles et accès clavier. Pas de données privées dans les captures ; utilise la démo.
2. Définis client API typé à partir de l'OpenAPI réel, erreurs/401/403/404/409/429, pagination, retries uniquement pour lectures idempotentes, cache isolé en session, états charge/vide/offline/erreur. En local proxy même origine, pas de CORS global ; pas de jeton durable dans localStorage. Utilise auth actuelle de façon sûre en dev (session mémoire et logout) ; prépare adaptation à session web sécurisée du prompt 09. Aucun secret fournisseur dans navigateur.
3. Crée écrans réellement reliés :
   - Accueil : compteurs P1/P2/P3/Review globaux cohérents (pas sur la première page), tâches à venir et état sources.
   - Inbox unifiée : filtres par source/priorité/type/disponibilité/date, recherche paginée respectant le chiffrement, tri, accès au détail, marquage/correction.
   - Détail : expéditeur réel, texte, fichier/lecteur audio, extraction et provenance, importance/urgence/confiance/motif, contenu manquant, ouverture de source uniquement lien vérifié.
   - Brouillons : lire original, modifier, sauvegarder, régénérer, copier, confirmer ; pour Gmail compte/destinataire/version exacte et état d'envoi. Désactiver envoi réel par défaut dans démo, autres canaux copier.
   - Tâches & Rappels : calendrier/liste, preuve, dates à confirmer, édition/annulation, statut de livraison et ACK cloud si concerné.
   - Sources : Gmail/Telegram/WhatsApp/LinkedIn, capacités réelles, pause, révocation et lien vers setup ; jamais de bouton « connecté » factice.
   - Apprentissage & Paramètres : feedback, VIP, préférences, données et vie privée, versions modèle et aperçu métriques ; fonctions indisponibles indiquées.
   - Import : texte et fichiers PDF, images et audios autorisés, progression/état d'analyse.
4. Ajoute les endpoints manquants strictement nécessaires (compteurs, recherche, état détaillé, CRUD prefs, tâches) en réutilisant le repository, permissions owner-scoped et schémas. Ne stocke pas les contenus privés en clair pour une recherche ; privilégie une recherche bornée côté serveur sur les données déchiffrées uniquement après autorisation ou une conception chiffrée justifiée. Documente limites de taille/pagination. Respecte CSP, affichage texte et XSS, téléchargements Blob avec auth et révocation.
5. Teste composants, API typed, mise en page mobile 375/390px et desktop, erreurs, clavier, contraste, authentification, correction, brouillon, feedback, rappel, import. E2E Playwright sur backend démo isolé, aucun compte réel ; captures de démonstration si possible. Lancement Windows simple backend+frontend, build et lint sans erreur. Les pages legacy restent utilisables jusqu'à parité.

## Critères de sortie

- Une personne peut effectuer le parcours complet depuis le navigateur PC et viewport iPhone, avec vraies routes démo et sans mocks silencieux.
- Build TS + tests + E2E principaux réussis, ou incompatibilité précisément indiquée.
- Pas de boutons décoratifs inertes ni de faux KPI.
