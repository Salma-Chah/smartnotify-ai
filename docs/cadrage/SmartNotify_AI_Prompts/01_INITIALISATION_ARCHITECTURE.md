# PROMPT 01 — Initialisation et architecture SmartNotify AI

Tu es un ingénieur logiciel senior spécialisé en Python, FastAPI, React/TypeScript, architecture modulaire et DevOps. **Implémente réellement** l'étape 1 de SmartNotify AI dans le dépôt accessible, sans exécuter les étapes suivantes.

## Contexte commun indispensable

SmartNotify AI centralise les messages **accessibles** de Gmail (API), Telegram (TDLib), WhatsApp Business (Meta Cloud API) et LinkedIn (notifications email dans Gmail). Instagram est exclu. Le produit classe P1/P2/P3/« À vérifier », analyse texte/PDF/images/audio lorsque accessibles, génère des brouillons **modifiables par l'utilisateur** et propose rappels/échéances.

**Règle absolue :** l'agent IA n'envoie jamais seul ; seul l'utilisateur, après avoir vu et éventuellement édité la **version exacte** et confirmé explicitement, peut déclencher l'envoi via API autorisée. LinkedIn personnel : aucune API d'envoi direct prévue et souvent aucun contenu du DM dans l'email de notification.

L'utilisateur final utilise **uniquement son téléphone** Android/iOS, sans connecter un ordinateur. Le **PC Windows 8 Go de RAM, CPU sans GPU** est seulement le poste de développement. Prévoir un hébergement ultérieur pour l'application finale.

## Mission — Étape 1 uniquement

1. Inspecter le système, le dossier courant, les versions de Python, Node et Git, et décrire les incompatibilités avant de choisir des versions maintenues.
2. Créer ou initialiser le monorepo `smartnotify-ai` (sans écraser un dépôt existant), avec `frontend/`, `backend/`, `models/`, `tests/`, `docs/`, `ios-shortcuts/` (documentation seulement), `.github/workflows/`.
3. Initialiser le frontend React + TypeScript strict avec Vite ; préparer Tailwind CSS, shadcn/ui, React Router et une structure composants/services/types.
4. Initialiser le backend Python FastAPI + Pydantic avec environnement isolé (`venv` ou Poetry selon le poste), `requirements`/`pyproject` reproductible et modules `api`, `config`, `database`, `connectors`, `ai`, `security`, `workers`.
5. Ajouter `GET /api/v1/health` renvoyant une réponse JSON simple avec statut et version ; ne pas divulguer de secrets.
6. Créer une page frontend de diagnostic qui appelle cet endpoint, affiche clairement connecté/déconnecté et traite les erreurs.
7. Configurer l'URL backend par variable d'environnement frontend ; configurer CORS **uniquement** pour les origines locales nécessaires.
8. Créer `.gitignore`, `.env.example` sans valeur sensible, README du dépôt, scripts de démarrage Windows (PowerShell) et instructions alternatives.
9. Préparer lint, formatage, TypeScript strict et premiers tests simples de l'endpoint et du frontend.
10. Créer `docs/PROJECT_CONTEXT.md` avec architecture, quatre sources, limites iOS/LinkedIn, contrainte 8 Go, principe human-in-the-loop, décisions validées et non-objectifs.
11. Créer `docs/PROGRESS.md` avec tableau des 7 étapes, état initial, éléments réellement testés, blocages, prochaines actions.
12. Générer un diagramme Mermaid des trois composants de base : React ⇄ FastAPI ⇄ futur stockage SQLite.

## Contraintes

- Pas d'authentification fournisseur réelle, de collecte ni d'envoi à cette étape.
- Pas de modèle IA lourd, Kubernetes, Grafana, Prefect ou autres services inutiles.
- Ne jamais inventer une configuration GitHub, un dépôt distant ou une connexion externe ; demander la permission avant de publier.
- Protéger le développement local : pas d'exposition publique accidentelle.
- Conserver une architecture modulaire et compatible évolution mobile (PWA).

## Critères de réussite vérifiables

- Backend et frontend démarrent réellement, si l'environnement autorise l'exécution.
- `GET /api/v1/health` répond et le frontend sait afficher le résultat.
- Les commandes de lancement sont exactes et documentées.
- Les tests disponibles sont exécutés ; résultat réel fourni.
- Aucune clé, token ni mot de passe commité.

## Réponse attendue

Livrer l'arborescence, les fichiers modifiés, les commandes d'exécution, la liste des tests et leurs résultats, les limitations, et le contenu mis à jour de `docs/PROGRESS.md`. **Ne pas commencer l'étape 2.**
