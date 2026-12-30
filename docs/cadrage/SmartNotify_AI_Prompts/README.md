# SmartNotify AI — Guide d'exécution des 7 prompts

**Version : 1.0 — Décembre 2026**  
**Objectif :** construire progressivement SmartNotify AI, un assistant intelligent de gestion des messages, avec automatisation de la collecte lorsque les API le permettent, tri par importance, brouillons IA modifiables, rappels et envoi **uniquement après validation explicite de l'utilisateur**.

## 1. Comment utiliser ce dossier

Ce dossier comprend **sept fichiers `.md`**, un prompt complet par étape. Tu peux ouvrir un fichier dans VS Code, copier tout son contenu et l'exécuter dans ton assistant de développement (ChatGPT Work, Codex ou autre assistant disposant de l'accès au projet).

1. Commencer par **`01_INITIALISATION_ARCHITECTURE.md`**.
2. Demander à l'assistant de travailler dans le **même dépôt** à chaque nouvelle étape, sans repartir de zéro.
3. À la fin d'une étape, vérifier le code produit, les tests réellement exécutés et les éventuels blocages. Ne pas considérer une simulation comme une intégration réellement opérationnelle.
4. Conserver à jour `docs/PROJECT_CONTEXT.md` et `docs/PROGRESS.md` dans le dépôt de développement.
5. Passer à la prochaine étape **seulement après vérification** des critères de validation de l'étape précédente.
6. Si un compte développeur, une approbation API ou une clé est nécessaire, configurer cela de manière sécurisée et **ne jamais placer un secret dans le chat, le dépôt Git ou des captures**.

> Ces fichiers sont des **prompts de construction**, pas le code source déjà développé. Certaines fonctions exigent des comptes et accès externes et devront être testées réellement.

## 2. Vision fonctionnelle de SmartNotify AI

- **Collecte** des messages et notifications accessibles via des connecteurs officiels et autorisés, sans manipulations répétées de l'utilisateur final.
- **Classification** en P1 (important), P2 (moyen), P3 (non prioritaire) et « À vérifier », avec une urgence indépendante.
- **Analyse** des contenus texte et, lorsque disponibles, audio, PDF et images.
- **Personnalisation** par règles, contacts/entreprises VIP et corrections de classements.
- **Brouillons IA** générés automatiquement ou sur demande, que l'utilisateur peut **modifier, régénérer et enregistrer**.
- **Envoi contrôlé :** uniquement après une décision explicite de l'utilisateur sur la version exacte du message, via une API autorisée. **Jamais d'envoi autonome par l'agent IA.**
- **Actions et rappels** pour devoirs, rendez-vous, réponses attendues et échéances ; confirmation des dates ambiguës.
- **Interface mobile** pour Android et iPhone. L'utilisateur final ne doit pas connecter WhatsApp à un ordinateur ni avoir besoin de posséder un PC. Le poste Windows 8 Go sert uniquement au **développement** ; un hébergement est prévu pour l'usage indépendant du téléphone.

## 3. Sources retenues (Instagram exclu)

| Source | Collecte | Envoi depuis SmartNotify |
|---|---|---|
| **Gmail** | API Gmail avec OAuth | Possible après autorisation `gmail.send`, édition et confirmation explicite |
| **Telegram** | Client TDLib authentifié si la connexion est autorisée et validée | Possible via client autorisé après validation explicite |
| **WhatsApp Business** | Meta WhatsApp Business Platform / Cloud API, numéro et compte éligibles | Possible selon conditions Meta et fenêtre de conversation/modèles approuvés ; validation explicite |
| **LinkedIn personnel** | Détection **partielle** de notifications par email reçues dans Gmail | **Pas d'envoi direct** de DM LinkedIn ; proposer d'ouvrir LinkedIn et de copier le brouillon **uniquement si le contenu est suffisant** |

**Limite LinkedIn majeure :** les emails LinkedIn reçus peuvent simplement signaler « vous avez un nouveau message » **sans contenir son texte**. Dans ce cas, SmartNotify peut identifier un événement, donner une priorité indicative selon la nature de l'alerte et les métadonnées disponibles (expéditeur/VIP), mais ne doit **ni inventer le contenu ni fabriquer une réponse contextualisée**.

**Limite iOS :** pas d'API publique permettant de lire universellement toutes les notifications/messages des autres applications. L'architecture ne promet pas l'accès aux comptes WhatsApp personnels. WhatsApp Business Cloud API concerne les comptes/numéros professionnels éligibles.

## 4. Stack et contraintes

| Domaine | Choix de référence |
|---|---|
| Frontend | React, TypeScript strict, Vite, Tailwind CSS, shadcn/ui, TanStack Query, React Router, PWA |
| Backend | Python, FastAPI, Pydantic, SQLAlchemy, Alembic |
| Données | SQLite en prototype local ; stockage des pièces jointes sécurisé |
| ML | Scikit-learn, TF-IDF, Logistic Regression ou SGDClassifier, Pandas |
| Multimodal | PyMuPDF, Tesseract OCR, faster-whisper tiny INT8, suivant disponibilité du contenu |
| LLM | Petit modèle multilingue quantifié (point de départ : Qwen2.5 1.5B Q4), Ollama ou moteur CPU compatible |
| MLOps | Pytest, Pandera, DVC, MLflow, Evidently ; Prefect optionnel |
| DevOps | Git, GitHub, GitHub Actions, Docker Compose ; monitoring minimal puis Prometheus/Grafana facultatifs |
| Infrastructure avancée | Kubernetes, Terraform, Feast uniquement si intérêt démontré / laboratoire séparé |

**Contrainte matérielle du développement local : Windows, 8 Go RAM, CPU sans GPU.** Un seul job IA lourd à la fois. Éviter Whisper et le LLM chargés simultanément. Ne pas faire tourner tout le stack MLOps/DevOps en permanence.

## 5. Plan d'exécution

| Ordre | Fichier | But | Critère de passage |
|---|---|---|---|
| 1 | `01_INITIALISATION_ARCHITECTURE.md` | Monorepo, FastAPI, React TS, premiers échanges | Front et API démarrent ; `/health` fonctionne |
| 2 | `02_BACKEND_BASE_DE_DONNEES.md` | SQLite, migrations, auth, API, jobs | CRUD, permissions et migrations testés |
| 3 | `03_CONNECTEURS_AUTOMATIQUES.md` | Gmail, Telegram, WhatsApp Business, LinkedIn via Gmail | Connecteurs testés ou limites bloquantes documentées, sans prétendre qu'ils fonctionnent tous |
| 4 | `04_INTELLIGENCE_ARTIFICIELLE.md` | Classification, multimodal, personnalisation, LLM | Pipeline testable, mesures de qualité et RAM |
| 5 | `05_DASHBOARD_ENVOI_RAPPELS.md` | UI mobile, éditeur, validation humaine, rappels | Parcours utilisateur complet ; envoi simulé puis autorisé seulement après tests |
| 6 | `06_MLOPS_DEVOPS.md` | Expériences, modèles, CI/CD et observabilité | Pipelines reproductibles et services optionnels isolés |
| 7 | `07_TESTS_SECURITE_DEPLOIEMENT.md` | Tests E2E, sécurité, performance et déploiement | Bilan sourcé : opérationnel / simulé / bloqué |

## 6. Démonstration cible : un parcours complet

1. Un email est reçu dans Gmail et synchronisé sans action manuelle récurrente.
2. SmartNotify l'enregistre, le classe P1/P2/P3 ou « À vérifier » et extrait les informations autorisées.
3. Une proposition de brouillon apparaît dans l'interface.
4. L'utilisateur **modifie** le texte si nécessaire, vérifie le destinataire et le compte.
5. L'utilisateur **confirme explicitement** l'envoi ; le backend vérifie les autorisations et évite les doubles envois.
6. Un statut d'envoi fiable apparaît ; en cas de résultat incertain, **pas de renvoi automatique aveugle**.
7. Une échéance éventuelle est proposée sous forme de rappel, jamais fixée arbitrairement si ambiguë.

Pour LinkedIn via Gmail, les étapes 3 à 6 ne sont pas promises : seul le contenu réellement présent peut être analysé.

## 7. Vérifications obligatoires après chaque prompt

- [ ] Fichiers réellement créés ou modifiés identifiés.
- [ ] Dépendances et commandes de lancement documentées.
- [ ] Tests **exécutés** et résultats présentés (sans inventer de succès).
- [ ] Fonctionnalités réelles distinguées des mocks/simulations.
- [ ] Aucune donnée privée / secret dans le code, les logs ou Git.
- [ ] Limites d'accès API et contraintes iOS précisées.
- [ ] `docs/PROGRESS.md` actualisé avec état, blocages et prochaine étape.
- [ ] Aucun envoi autonome par l'IA.

## 8. Règle de conduite pour tout assistant exécutant les prompts

Inspecter d'abord le dépôt et lire ce README ainsi que les fichiers de suivi. Préserver l'existant, réaliser uniquement l'étape demandée, préférer une livraison partielle honnête à une fonctionnalité fictive et demander l'autorisation avant une action externe sensible (connexion à compte, envoi réel, publication ou déploiement payant). Aucune clé dans les fichiers versionnés. Documenter les arbitrages techniques dans `docs/PROJECT_CONTEXT.md`.

**Départ recommandé :** ouvrir `01_INITIALISATION_ARCHITECTURE.md` et copier intégralement son texte dans un assistant de programmation ayant accès au répertoire du projet.
