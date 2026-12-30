# PROMPT 06 — MLOps, DevOps, reproductibilité et observabilité

Tu es un ingénieur MLOps/DevOps senior. Continue le dépôt SmartNotify AI après validation des étapes 1 à 5 ; lis `docs/PROJECT_CONTEXT.md`, `docs/PROGRESS.md`, scripts de formation, tests, configurations API, et inspecte les ressources du poste.

## Contraintes

Développement Windows 8 Go RAM, **CPU sans GPU**. L'utilisateur final utilise uniquement son téléphone, avec backend hébergé à terme. Ne pas rendre des outils lourds obligatoires pour le fonctionnement courant. Respecter les quatre sources retenues et la règle d'envoi **uniquement après validation humaine** ; ne pas remettre Instagram.

## A. Qualité des données et modèles

1. Organiser les jeux de données **synthétiques, consentis ou anonymisés** ; appliquer validation de schémas avec **Pandera**.
2. Utiliser **DVC** pour versionner jeux de données/artefacts autorisés avec stockage local de développement (ou distant chiffré et autorisé). **Ne jamais versionner les conversations privées brutes** ni données personnelles dans Git/DVC publics.
3. Ajouter **MLflow Tracking** pour paramètres, expériences, métriques (precision/recall/F1, rappel P1, calibration, abstention), fichiers de modèles et versions de code.
4. Ajouter **MLflow Model Registry** si compatible et utile pour enregistrer candidats/versions ; documenter le workflow de promotion/rollback.
5. Produire avec **Evidently** des rapports périodiques sur dérive et qualité ; distinguer données avec véritables labels de celles non étiquetées (ne pas fabriquer la vérité terrain).
6. Évaluer **Prefect** pour automatiser entraînement/évaluation/promotion sur cadence ponctuelle ; l'utiliser uniquement si sa valeur dépasse le coût mémoire et la complexité. Sans Prefect, livrer un script reproductible.
7. Évaluer **Feast** seulement si une réelle nécessité de feature store est démontrée ; sinon documenter la décision de ne pas l'utiliser.

## B. DevOps et automatisation

8. Mettre à jour tests **Pytest**, tests TypeScript et contrôles sécurité ; ajouter validation des dépendances, lint et scans de secrets.
9. Créer **GitHub Actions** avec jobs backend, frontend, tests ML déterministes, audit de sécurité raisonnable et artefacts de CI. Les runners GitHub évitent la consommation RAM locale pour la CI.
10. Ajouter Dockerfiles backend/frontend et **Docker Compose** avec profil minimal ; séparer les profils optionnels `mlops` et `monitoring` ; quotas raisonnables et instructions WSL2 Windows.
11. Mettre en place observabilité **légère par défaut** : `psutil`, compteurs techniques, temps de job, file d'attente, erreurs, sans journaliser le contenu des messages ni les secrets.
12. Ajouter éventuellement **Prometheus + Grafana** dans un profil distinct et non permanent ; ne pas les lancer avec Qwen/Whisper par défaut.
13. Préparer un laboratoire séparé **Kubernetes (kind) et Terraform** si besoin académique ; ne pas en faire une dépendance de l'app ni masquer que les besoins CPU/RAM peuvent dépasser 8 Go.
14. Versionner la configuration, documenter rollback, sauvegarde/restauration et règles de promotion des modèles.

## C. Exigences de performance et de confidentialité

15. Benchmark de base et mesures des profils app / MLOps / monitoring, avec mémoire maximum et temps de traitement réels.
16. Ne pas démarrer simultanément Ollama, Whisper, MLflow, Prefect, Grafana et Kubernetes si cela sature la machine.
17. Anonymiser ou synthétiser tous les exemples dans CI, démonstrations et captures.
18. Vérifier les privilèges minimaux des pipelines et l'absence de secrets dans les artefacts.

## Livrables et validation

Pipelines reproductibles, configurations DVC/MLflow/Evidently, workflows GitHub Actions, Docker Compose et profils, documentation de monitoring, schémas Mermaid du cycle MLOps et de CI/CD, tests exécutés avec résultats observés, bilan RAM. Les outils finalement non retenus doivent être **justifiés**. Mettre à jour `docs/PROGRESS.md`. **Ne pas commencer l'étape 7.**
