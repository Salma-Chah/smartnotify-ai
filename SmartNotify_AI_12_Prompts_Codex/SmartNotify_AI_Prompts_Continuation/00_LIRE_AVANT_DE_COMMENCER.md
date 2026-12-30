# SmartNotify AI — Prompts de continuation V1

**Préparé à partir du ZIP « SMART NOTIFY AI.zip » — 21 décembre 2026.**

## Comment utiliser ce pack

1. Ouvre **le dossier original de SmartNotify AI** dans Codex (celui où se trouvent backend, cloud, docs et les lanceurs Windows). Conserve une copie privée intacte de l'original et ne partage pas sa .local.
2. Décompresse ce pack de prompts dans un autre dossier, ou dans `docs/continuation/prompts/` si tu veux le consulter dans le dépôt. Chaque fichier 01 à 12 est un prompt complet et autonome : copie son texte entier dans Codex, **un à la fois**.
3. Laisse Codex réaliser toute l'étape : code, tests, corrections, documentation. Il doit avancer sur tout ce qui est localement possible sans te demander de confirmer chaque détail. Il ne doit pas dépasser les actions externes autorisées.
4. Lis son bilan, notamment `docs/continuation/STATUS.md`. Si `READY_FOR_NEXT_PROMPT: YES`, envoie le prompt suivant. Si NO (par exemple une migration défaillante), demande de corriger les critères FAIL du même prompt avant de continuer. Si un vrai compte fournisseur ou une permission manque mais n'empêche pas les autres modules, Codex doit livrer des mocks/tests et continuer les tâches locales ; le bilan liste le pilote réel à faire.
5. Garde le même dépôt et, de préférence, la même conversation de Codex ; si le contexte est réinitialisé, le prochain prompt lui fait lire le fichier STATUS. Ne recopie pas l'ancien pack de sept prompts dans l'ordre depuis zéro.
6. Aucun achat ou déploiement public, transfert de données réelles, activation de déclencheur Google ou envoi de message ne doit être fait automatiquement. Un réel hébergement et les consentements fournisseurs seront nécessaires pour la V1 utilisable sur smartphone avec PC éteint.

## Diagnostic de reprise

Ce diagnostic est une revue statique du ZIP et de ses docs ; je n'ai pas ouvert les bases/logs personnels, ni exécuté à nouveau les tests applicatifs. Les preuves réelles sont **celles rapportées par le projet**, à reproduire au prompt 01.

| Module | État / preuve dans l'archive |
|---|---|
| FastAPI, SQLAlchemy/SQLite, Alembic 0001–0007, historique propriétaire | Code existant, tests backend |
| Whisper CPU + vocaux Telegram | Code et essais réels rapportés (docs/TEST_RESULTS.md) |
| Gmail read-only | Import réel et autorisation rapportés, synchronisation locale |
| LinkedIn | Notifications Gmail authentifiées ; DM souvent indisponible |
| WhatsApp Business | Webhook signé et Graph simulés ; pilote réel non vérifié |
| Classification | TF-IDF + logreg, 21 cas synthétiques corrects ; 217/354 en review sur historique non annoté. Le worker exclut whatsapp_business. |
| Personnalisation | Table feedback, priority_manual et règles VIP existent ; entraînement individualisé/versionné à compléter |
| Brouillons | Qwen 1.5B via Ollama ; Gmail seulement ; édition/approbation + envoi manuel contrôlé |
| Rappels | Gmail + notification Gmail téléphone observée ; Apps Script simulé ; les modifications locales après transfert ne sont pas propagées |
| Pièces jointes | Téléchargement sur demande et audio existants ; extraction PDF/image et OCR manquants |
| UI | Deux pages HTML locales (/brouillons, /rappels) ; aucun frontend React dans le ZIP |
| Production | API locale, coffre DPAPI et auth prototype ; PWA, MFA/HTTPS, serveur autonome, isolation décodeurs et recette de production à finaliser |

Sources internes : `docs/PROGRESS.md`, `docs/PROJECT_CONTEXT.md`, `docs/TEST_RESULTS.md`, `docs/BACKEND.md`, `docs/CONNECTEURS.md`, `docs/SECURITY_SCOPE.md`, code et cahier des charges. Le dernier suivi rapporte **77 tests automatisés réussis** ; ce n'est pas un résultat de nouvelle exécution.

## Ordre des prompts

| N° | Chantier | Résultat attendu avant passage |
|---|---|---|
| 01 | Reprise et sécurité du dépôt | Baseline testée et inventaire de l'existant |
| 02 | Rappels avec PC éteint | Modification/annulation synchronisée ou bloquée honnêtement, livraison unique testée |
| 03 | Connecteurs et pipeline | Collecte cohérente, WhatsApp classifiable, provenance et état |
| 04 | OCR, PDF, audio et fichiers | Extraction multimodale sécurisée et tests |
| 05 | ML personnalisé | Corrections intégrées, modèle comparé/versionné, gestion incertitude |
| 06 | Brouillons, tâches, rappels | Assistant multi-source modifiable, sans envoi autonome |
| 07 | Dashboard React | UI mobile/desktop reliée à la vraie API démo |
| 08 | PWA et notifications | Installation préparée, push sécurisé simulé |
| 09 | Sécurité et OAuth web | Auth web, permissions, données et tests de sécurité |
| 10 | Workers, MLOps, DevOps | Stack et tests reproductibles, ressources mesurées |
| 11 | Hébergement indépendant | Déploiement préparé, extinction du PC simulée et migration de rappels |
| 12 | Recette finale | V1 validée, preuves et limites, guide de livraison |

## Principaux arbitrages

- Réutiliser le backend actuel plutôt que réinitialiser le projet. Une PWA React est retenue selon le cahier des charges ; pas d'app native obligatoire.
- Backend hébergé unique comme cible de disponibilité. Apps Script reste une transition Gmail et doit être réconcilié avant bascule.
- Préserver l'envoi Gmail déclenché explicitement par l'utilisateur, déjà implémenté dans la version récente du projet ; garder copie seule pour les autres canaux tant que leurs permissions/envois n'ont pas été validés. Le PDF historique avait une interdiction de tout envoi plus stricte que les documents récents.
- Recourir à des outils ML/DevOps légers par défaut, profils lourds optionnels sur 8 Go ; pas de réentraînement du LLM, mais amélioration du classifieur à partir de feedback opt-in.
- Des essais fournisseur réels, l'hébergement et un test iPhone physique restent des dépendances externes. Aucun prompt ne doit promettre leur réussite en l'absence des accès nécessaires.
- Attention : le ZIP initial contient des bases de données, sauvegardes, logs, fichiers audio, un JSON OAuth de bureau et une .venv. Le nouveau pack ne contient que des instructions Markdown. Ne partage pas le ZIP initial publiquement ; exclure les fichiers personnels d'une release. Ne présume pas qu'un secret a fuité simplement parce qu'un fichier existe.

## Prompt de reprise si Codex s'arrête au milieu

Copie ceci dans la même conversation ou avec le même dossier de travail :

> Reprends **le dernier prompt en cours** de SmartNotify AI. Lis le prompt initial, docs/continuation/STATUS.md, docs/PROGRESS.md, les modifications et les résultats de tests. Identifie précisément les critères non terminés. Continue directement l'implémentation et les tests, corrige les erreurs, sans refaire les fonctions validées ni te limiter à un plan. Ne touche pas aux données réelles, ne déclenche pas d'action externe non autorisée. Si une permission/ressource externe manque, réalise le reste et simule ce qui est possible. Mets à jour les documents et termine avec READY_FOR_NEXT_PROMPT: YES/NO, des preuves et les blocages exacts. Ne commence pas l'étape suivante.

## Important

Les fichiers 01–12 contiennent chacun le même contrat d'exécution pour éviter que Codex oublie les contraintes. Les numéros correspondent à **la continuation actuelle**, et non aux sept anciens prompts. Commence par 01 de ce nouveau pack.
