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


---

# PROMPT 01 — Reprendre exactement l'existant, reproduire et sécuriser le point de départ

## Contrat d'exécution commun (obligatoire)

Tu travailles directement dans le **dépôt existant SmartNotify AI**, sur le chantier ci-dessous. Agis comme ingénieur senior : inspecte, fais les changements réels, exécute les validations et corrige les erreurs dans la même session jusqu'à atteindre les critères. Ne te limite pas à proposer du code, à expliquer ou à donner un plan. Ne réinitialise pas le dépôt ; respecte les modifications existantes. Lis d'abord les éventuels AGENTS.md, `README.md`, `docs/PROJECT_CONTEXT.md`, `docs/PROGRESS.md`, `docs/TEST_RESULTS.md` et le bilan du prompt précédent. Vérifie les chemins et versions réels : adapte les noms proposés au code existant. N'écrase ni les modifications non commitées ni les données.

**Autonomie :** prends les décisions techniques raisonnables et documente-les, sans demander des validations intermédiaires pour les actions locales non destructives. Si une sous-tâche nécessite une permission fournisseur, un secret, un smartphone, de l'argent, une publication ou un envoi réel, ne l'invente pas et ne contourne rien : fais les autres sous-tâches, prépare un test simulé et une procédure précise, puis signale le blocage à la fin. Ne publie/push/déploie, ne lis de nouvelles données privées, ne transfère de données réelles et n'envoie aucun message de test réel sans autorisation explicite. Aucun secret, contenu privé, base, sauvegarde, fichier .local ou logs sensibles dans Git, les artefacts, les rapports ou la réponse. Utilise des fixtures fictives et une base isolée. Ne teste jamais en modifiant la base réelle.

**Périmètre :** Gmail, Telegram (bot dédié et associé), WhatsApp Business via API officielle, LinkedIn uniquement via notifications Gmail (pas de DM absent inventé) ; import volontaire via iPhone ; Instagram exclu. IA = brouillons modifiables, jamais d'envoi autonome ; Gmail peut envoyer uniquement sur confirmation humaine explicite du texte exact, du destinataire et du compte, avec permission distincte. Pour les autres canaux, copie du brouillon tant qu'un envoi sûr et officiellement permis n'est pas démontré. Les rappels personnels autorisés sont distincts des réponses. PC Windows 8 Go RAM sans GPU ; un job IA lourd à la fois. Cible finale : PWA iPhone/Android, backend hébergé et indépendant du PC. Aucun accès intrusif aux notifications ou conversations privées.

**Fin de chaque chantier :** tests ciblés + régression adaptée (suite backend complète, et frontend/Node si présent) réellement exécutés, correction de tout échec introduit, aucune assertion de succès non vérifiée. Mets à jour `docs/PROGRESS.md`, `docs/PROJECT_CONTEXT.md` si décision et `docs/TEST_RESULTS.md` (date, commandes, résultats, réel/simulé, limites). Crée ou mets à jour `docs/continuation/STATUS.md` avec le numéro, critères PASS/FAIL/BLOQUÉ, fichiers, migrations/rollback, commandes de démarrage et de tests, risques, prochaines dépendances, et `READY_FOR_NEXT_PROMPT: YES/NO` (NO si un défaut empêche une suite sûre ; ne cache pas les blocages externes). Si Git existe, conserve un diff propre et propose un commit local uniquement si le workspace et ses instructions le permettent, jamais un push automatique. Termine par un rapport concis. Ne commence pas le prompt suivant : termine tout ce qui est réalisable dans celui-ci.

## Situation au moment de la reprise

Le ZIP contient déjà `backend/app/`, Alembic **0001 à 0007**, les tests, les lanceurs Windows, deux pages HTML locales (`/brouillons` et `/rappels`), et `cloud/gmail_reminders` / `cloud/gmail_sync`. Les docs rapportent 77 tests passés ; ce chiffre n'est pas une garantie de l'état de la machine actuelle. Il n'existe pas de dossier frontend React dans le ZIP. Le modèle local TF-IDF + Logistic Regression et Qwen via Ollama sont déjà présents ; Whisper reçoit réellement les vocaux du bot Telegram. Ne refais rien qui fonctionne.

## Travail à réaliser

1. Inventorie les fichiers et la configuration Git (si présente), détecte Python/Node, Docker facultatif, RAM/disque/binaire OCR, modèles en cache et versions disponibles. Ne lis ni n'affiche la valeur des secrets, ne consulte pas le contenu des vraies bases ou des logs privés. Distingue fichiers de source, dépendances, artefacts et données.
2. Contrôle le .gitignore et l'exclusion effective de `.local/`, `.env`, JSON OAuth privés, `.venv/`, bases SQLite/WAL, logs, audios, identifiants, `node_modules/`, builds et caches. Le ZIP reçu contient notamment un environnement virtuel, des bases, des sauvegardes et un fichier OAuth de bureau sous .local. Ne les copie pas vers un nouveau ZIP ou Git. Scanne les fichiers versionnés sans afficher les valeurs détectées ; si exposition confirmée, indique les catégories à révoquer/renouveler, ne révoque pas seul.
3. Prépare un environnement reproductible isolé ; ne réutilise pas une .venv Windows sur Linux. Utilise les dépendances existantes, conserve la compatibilité PyAV/faster-whisper, n'installe pas deux fois les modèles. Vérifie `python -m pytest -q tests` depuis backend, les contrôles Ruff disponibles et `node --test cloud/gmail_reminders/Code.test.cjs` si Node présent. Vérifie migrations upgrade sur base fictive puis sauvegarde/restauration. Lance l'API en mode démo sur loopback et teste health/login/listes/détails, sans accès externe.
4. Corrige les régressions techniques de départ seulement (config, dépendances, tests réellement défaillants) avec preuve avant/après ; ne change pas la logique produit pour faire passer un test ni ne supprime de test.
5. Compare les exigences originales dans `docs/cadrage` aux fonctions réellement présentes. Le PDF historique interdit l'envoi alors que les prompts plus récents, PROJECT_CONTEXT et le code implémentent l'envoi Gmail après confirmation. Documente cette évolution sans réactiver d'envoi automatique. Rédige `docs/continuation/BASELINE.md` : matrice par exigence, preuves fichier/test, manque, risque, ordre de traitement.
6. Prépare un lanceur de dev/test unique ou une procédure claire utilisant les lanceurs existants, avec variables d'exemple, et une sauvegarde de test. Ne démarre pas les workers de compte réel automatiquement.

## Critères de sortie

- Installation/test en environnement isolé reproductibles ; résultats exacts et environnement consignés.
- API locale démo, schéma/migrations et protections existantes vérifiés ; tout blocage explicite.
- Inventaire des écarts et secrets potentiels sans valeur divulguée ; pas de copie inutile des données privées.
- Les étapes suivantes peuvent partir d'une base saine, et le fichier STATUS constitue la mémoire de l'exécution.


---

# PROMPT 02 — Fiabiliser les rappels Gmail cloud : modification, annulation, livraison unique

## Contrat d'exécution commun (obligatoire)

Tu travailles directement dans le **dépôt existant SmartNotify AI**, sur le chantier ci-dessous. Agis comme ingénieur senior : inspecte, fais les changements réels, exécute les validations et corrige les erreurs dans la même session jusqu'à atteindre les critères. Ne te limite pas à proposer du code, à expliquer ou à donner un plan. Ne réinitialise pas le dépôt ; respecte les modifications existantes. Lis d'abord les éventuels AGENTS.md, `README.md`, `docs/PROJECT_CONTEXT.md`, `docs/PROGRESS.md`, `docs/TEST_RESULTS.md` et le bilan du prompt précédent. Vérifie les chemins et versions réels : adapte les noms proposés au code existant. N'écrase ni les modifications non commitées ni les données.

**Autonomie :** prends les décisions techniques raisonnables et documente-les, sans demander des validations intermédiaires pour les actions locales non destructives. Si une sous-tâche nécessite une permission fournisseur, un secret, un smartphone, de l'argent, une publication ou un envoi réel, ne l'invente pas et ne contourne rien : fais les autres sous-tâches, prépare un test simulé et une procédure précise, puis signale le blocage à la fin. Ne publie/push/déploie, ne lis de nouvelles données privées, ne transfère de données réelles et n'envoie aucun message de test réel sans autorisation explicite. Aucun secret, contenu privé, base, sauvegarde, fichier .local ou logs sensibles dans Git, les artefacts, les rapports ou la réponse. Utilise des fixtures fictives et une base isolée. Ne teste jamais en modifiant la base réelle.

**Périmètre :** Gmail, Telegram (bot dédié et associé), WhatsApp Business via API officielle, LinkedIn uniquement via notifications Gmail (pas de DM absent inventé) ; import volontaire via iPhone ; Instagram exclu. IA = brouillons modifiables, jamais d'envoi autonome ; Gmail peut envoyer uniquement sur confirmation humaine explicite du texte exact, du destinataire et du compte, avec permission distincte. Pour les autres canaux, copie du brouillon tant qu'un envoi sûr et officiellement permis n'est pas démontré. Les rappels personnels autorisés sont distincts des réponses. PC Windows 8 Go RAM sans GPU ; un job IA lourd à la fois. Cible finale : PWA iPhone/Android, backend hébergé et indépendant du PC. Aucun accès intrusif aux notifications ou conversations privées.

**Fin de chaque chantier :** tests ciblés + régression adaptée (suite backend complète, et frontend/Node si présent) réellement exécutés, correction de tout échec introduit, aucune assertion de succès non vérifiée. Mets à jour `docs/PROGRESS.md`, `docs/PROJECT_CONTEXT.md` si décision et `docs/TEST_RESULTS.md` (date, commandes, résultats, réel/simulé, limites). Crée ou mets à jour `docs/continuation/STATUS.md` avec le numéro, critères PASS/FAIL/BLOQUÉ, fichiers, migrations/rollback, commandes de démarrage et de tests, risques, prochaines dépendances, et `READY_FOR_NEXT_PROMPT: YES/NO` (NO si un défaut empêche une suite sûre ; ne cache pas les blocages externes). Si Git existe, conserve un diff propre et propose un commit local uniquement si le workspace et ses instructions le permettent, jamais un push automatique. Termine par un rapport concis. Ne commence pas le prompt suivant : termine tout ce qui est réalisable dans celui-ci.

## Point de départ précis

`docs/PROJECT_CONTEXT.md` désigne ce chantier comme prioritaire. `backend/app/gmail_reminders.py`, `gmail_mobile_reminders.py`, `reminder_dates.py`, `backend/scripts/prepare_gmail_cloud.py` et `cloud/gmail_reminders/Code.gs` existent. Les docs indiquent que le transfert Apps Script a été testé en simulation ; le déclencheur est indépendant du PC, mais une modification locale post-transfert n'est pas propagée. Ne présume pas que le script est activé chez Google.

## Travail à réaliser

1. Étudie les états Task/Reminder, mobile_state, export, accusé de transfert, clés Apps Script et les tests Node/Python. Modélise un identifiant stable par compte/source/message/type/occurrence, une version monotone et une clé de livraison, sans dépendre du texte du sujet. Définis une source d'autorité et un seul livreur actif ; transitions local → cloud → local avec accusé, mode suspendu en cas de résultat incertain, pas de fenêtre où les deux expédient.
2. Implémente la synchronisation des modifications et annulations (tombstones versionnés), un outbox persistant et une réconciliation idempotente, avec rejeu, contrôle du propriétaire et des versions. Une mise à jour est réellement effective dans le cloud uniquement après accusé. Si Apps Script est encore utilisé, choisis un canal privé et authentifié officiellement compatible (par exemple un registre privé Google autorisé séparément, si faisable) ; ne crée pas de webhook « anyone » sans authentification, n'expose pas localhost et ne demande pas un scope Gmail excessif. Mets l'adaptateur en simulation par défaut. Si aucun canal Google sûr n'est disponible, bloque explicitement les éditions locales non synchronisables quand le cloud est actif et rends la gestion côté autorité possible ; prépare le transport sécurisé et le test avant activation. Ne déclare pas le défaut réparé en réel tant que l'ACK n'est pas observé.
3. Corrige les cas redémarrage, retry, expiration, rappel déjà livré, résultat d'envoi unknown, ancien export réinjecté, modification concurrente et annulation avant déclenchement ; si un envoi est en cours/indéterminé, affiche l'état et ne renvoie pas aveuglément. L'annulation reçue après envoi ne peut pas effacer une notification déjà livrée.
4. Parité dates entre Python et Apps Script (FR/EN/AR si possible, Africa/Casablanca, dates ambiguës à confirmer, heure d'été/Ramadan, date seule, événements passés). Fixe les seuils/offsets via préférences ; ne fabrique pas d'heure à partir d'une date ambiguë. Supprime toute boucle de rappel auto-importé.
5. Ajoute les tests croisés Python/Node sur horloge figée : modifier après transfert et arrêter l'instance locale → un seul rappel au nouvel horaire ; annuler et arrêter le local → aucun ; rejeu d'ancienne version, timeout avant/après ACK, panne / reprise ; état visible via API et page locale. Teste les fixtures sans compte réel.
6. Documente l'activation, la pause, la vérification manuelle sur une boîte de test et le plan de migration futur vers le scheduler hébergé. Apps Script reste SOLUTION DE TRANSITION Gmail, pas la base principale de la future PWA. N'active aucun déclencheur réel sans accord.

## Critères de sortie

- Régression automatisée des modifications/annulations et cas d'envoi indéterminé ; tests simulés clairement identifiés.
- Un seul moteur de livraison autorisé ; pas de doublon silencieux, pas d'édition locale présentée comme synchronisée sans ACK.
- Le pilote Google peut être réalisé avec une procédure pas-à-pas, ou blocage documenté sans compromettre les étapes 03+.


---

# PROMPT 03 — Fiabiliser la collecte multicanale et préparer les connexions sur téléphone

## Contrat d'exécution commun (obligatoire)

Tu travailles directement dans le **dépôt existant SmartNotify AI**, sur le chantier ci-dessous. Agis comme ingénieur senior : inspecte, fais les changements réels, exécute les validations et corrige les erreurs dans la même session jusqu'à atteindre les critères. Ne te limite pas à proposer du code, à expliquer ou à donner un plan. Ne réinitialise pas le dépôt ; respecte les modifications existantes. Lis d'abord les éventuels AGENTS.md, `README.md`, `docs/PROJECT_CONTEXT.md`, `docs/PROGRESS.md`, `docs/TEST_RESULTS.md` et le bilan du prompt précédent. Vérifie les chemins et versions réels : adapte les noms proposés au code existant. N'écrase ni les modifications non commitées ni les données.

**Autonomie :** prends les décisions techniques raisonnables et documente-les, sans demander des validations intermédiaires pour les actions locales non destructives. Si une sous-tâche nécessite une permission fournisseur, un secret, un smartphone, de l'argent, une publication ou un envoi réel, ne l'invente pas et ne contourne rien : fais les autres sous-tâches, prépare un test simulé et une procédure précise, puis signale le blocage à la fin. Ne publie/push/déploie, ne lis de nouvelles données privées, ne transfère de données réelles et n'envoie aucun message de test réel sans autorisation explicite. Aucun secret, contenu privé, base, sauvegarde, fichier .local ou logs sensibles dans Git, les artefacts, les rapports ou la réponse. Utilise des fixtures fictives et une base isolée. Ne teste jamais en modifiant la base réelle.

**Périmètre :** Gmail, Telegram (bot dédié et associé), WhatsApp Business via API officielle, LinkedIn uniquement via notifications Gmail (pas de DM absent inventé) ; import volontaire via iPhone ; Instagram exclu. IA = brouillons modifiables, jamais d'envoi autonome ; Gmail peut envoyer uniquement sur confirmation humaine explicite du texte exact, du destinataire et du compte, avec permission distincte. Pour les autres canaux, copie du brouillon tant qu'un envoi sûr et officiellement permis n'est pas démontré. Les rappels personnels autorisés sont distincts des réponses. PC Windows 8 Go RAM sans GPU ; un job IA lourd à la fois. Cible finale : PWA iPhone/Android, backend hébergé et indépendant du PC. Aucun accès intrusif aux notifications ou conversations privées.

**Fin de chaque chantier :** tests ciblés + régression adaptée (suite backend complète, et frontend/Node si présent) réellement exécutés, correction de tout échec introduit, aucune assertion de succès non vérifiée. Mets à jour `docs/PROGRESS.md`, `docs/PROJECT_CONTEXT.md` si décision et `docs/TEST_RESULTS.md` (date, commandes, résultats, réel/simulé, limites). Crée ou mets à jour `docs/continuation/STATUS.md` avec le numéro, critères PASS/FAIL/BLOQUÉ, fichiers, migrations/rollback, commandes de démarrage et de tests, risques, prochaines dépendances, et `READY_FOR_NEXT_PROMPT: YES/NO` (NO si un défaut empêche une suite sûre ; ne cache pas les blocages externes). Si Git existe, conserve un diff propre et propose un commit local uniquement si le workspace et ses instructions le permettent, jamais un push automatique. Termine par un rapport concis. Ne commence pas le prompt suivant : termine tout ce qui est réalisable dans celui-ci.

## Partie déjà existante

Utilise `gmail*.py`, `linkedin.py`, `telegram*.py`, `whatsapp.py`, `whatsapp_api.py`, `connector_fields.py`, `history.py`, `jobs.py` et les tests existants. Gmail lecture et Telegram bot ont des preuves réelles. WhatsApp Business = webhook et médias simulés seulement. LinkedIn = événement Gmail authentifié. Le worker de classement exclut actuellement `whatsapp_business` dans son tuple SOURCES.

## Travail à réaliser

1. Fais converger les importations vers un contrat interne (source/remote_id, compte, conversation, expéditeur fiable, received_at UTC, texte, métadonnées média, disponibilité, origine et consentement). Conserve les identifiants existants et le chiffrement. Pas de réécriture complète ; ajoute une migration seulement si nécessaire.
2. Complète le pipeline déclenché à l'import : texte → classification ; média reçu/accessible → job d'extraction, puis classification lorsque le contenu change. Ajoute les règles WhatsApp Business, évite doublons de jobs après rejeu ou crash, respecte les priorités manuelles, et traite l'arrivée tardive du texte. Ne laisse pas un vocal en attente être déclaré final.
3. Vérifie Gmail : import initial/incrémental, expiration curseur, révocation, pièces jointes, refresh/quotas, mails automatiques et exclusion ou marquage des notices SmartNotify. Prépare une interface service réutilisable pour OAuth web (l'API actuelle utilise un lanceur desktop ; ne supprime pas sa compatibilité), liens source et état de connexion. L'OAuth web sera durci/appairé au prompt 09.
4. Telegram : élargis le bot associé aux messages texte et média autorisés si non présent ; association à usage unique, rejet des chats tiers/groupes/forward non autorisés, reprise, jeton secret, déliaison et polling non concurrent. Ne prétends pas lire les autres conversations privées via le bot. TDLib reste hors MVP, sauf consentement ultérieur et étude distincte.
5. WhatsApp : réutilise le webhook dédié avec signature brute, challenge, identifiants Business/numéro et propriétaire, idempotence, filtrage événements/quotas. Teste texte/audio/document/image simulés et expiration de média. Pas de WhatsApp Web, QR de session personnelle, scraping, notification iOS ni contournement. Écris une procédure pilote avec numéro Meta test, HTTPS, scopes et configuration (vérifier documentation officielle au moment de l'essai). Pas de configuration Meta réelle sans accord.
6. LinkedIn : préserve la validation d'authenticité Gmail, classification événement/VIP, liens officiels disponibles et statut missing/partial ; pas de synthèse du DM absent.
7. Ajoute routes authentifiées de statut, dernière sync, retard, erreurs, capacités du connecteur et pause/révocation ; actions sensibles protégées. UI ultérieure utilisera ces contrats. Tests d'ownership, d'appartenance du compte, signatures, rejouabilité, delta et états dégradés.

## Critères de sortie

- Chaque connecteur conserve la preuve de ce qu'il collecte exactement.
- Un message WhatsApp fictif signé devient un message historique et un job de classification ; le texte tardif est retraité sans écraser une correction.
- Les 4 sources peuvent alimenter le même pipeline et afficher un état fiable, même sans identifiants réels.
- Pas d'élargissement non autorisé des permissions ni de collecte universelle promise.


---

# PROMPT 04 — Terminer le moteur d'analyse des fichiers accessibles

## Contrat d'exécution commun (obligatoire)

Tu travailles directement dans le **dépôt existant SmartNotify AI**, sur le chantier ci-dessous. Agis comme ingénieur senior : inspecte, fais les changements réels, exécute les validations et corrige les erreurs dans la même session jusqu'à atteindre les critères. Ne te limite pas à proposer du code, à expliquer ou à donner un plan. Ne réinitialise pas le dépôt ; respecte les modifications existantes. Lis d'abord les éventuels AGENTS.md, `README.md`, `docs/PROJECT_CONTEXT.md`, `docs/PROGRESS.md`, `docs/TEST_RESULTS.md` et le bilan du prompt précédent. Vérifie les chemins et versions réels : adapte les noms proposés au code existant. N'écrase ni les modifications non commitées ni les données.

**Autonomie :** prends les décisions techniques raisonnables et documente-les, sans demander des validations intermédiaires pour les actions locales non destructives. Si une sous-tâche nécessite une permission fournisseur, un secret, un smartphone, de l'argent, une publication ou un envoi réel, ne l'invente pas et ne contourne rien : fais les autres sous-tâches, prépare un test simulé et une procédure précise, puis signale le blocage à la fin. Ne publie/push/déploie, ne lis de nouvelles données privées, ne transfère de données réelles et n'envoie aucun message de test réel sans autorisation explicite. Aucun secret, contenu privé, base, sauvegarde, fichier .local ou logs sensibles dans Git, les artefacts, les rapports ou la réponse. Utilise des fixtures fictives et une base isolée. Ne teste jamais en modifiant la base réelle.

**Périmètre :** Gmail, Telegram (bot dédié et associé), WhatsApp Business via API officielle, LinkedIn uniquement via notifications Gmail (pas de DM absent inventé) ; import volontaire via iPhone ; Instagram exclu. IA = brouillons modifiables, jamais d'envoi autonome ; Gmail peut envoyer uniquement sur confirmation humaine explicite du texte exact, du destinataire et du compte, avec permission distincte. Pour les autres canaux, copie du brouillon tant qu'un envoi sûr et officiellement permis n'est pas démontré. Les rappels personnels autorisés sont distincts des réponses. PC Windows 8 Go RAM sans GPU ; un job IA lourd à la fois. Cible finale : PWA iPhone/Android, backend hébergé et indépendant du PC. Aucun accès intrusif aux notifications ou conversations privées.

**Fin de chaque chantier :** tests ciblés + régression adaptée (suite backend complète, et frontend/Node si présent) réellement exécutés, correction de tout échec introduit, aucune assertion de succès non vérifiée. Mets à jour `docs/PROGRESS.md`, `docs/PROJECT_CONTEXT.md` si décision et `docs/TEST_RESULTS.md` (date, commandes, résultats, réel/simulé, limites). Crée ou mets à jour `docs/continuation/STATUS.md` avec le numéro, critères PASS/FAIL/BLOQUÉ, fichiers, migrations/rollback, commandes de démarrage et de tests, risques, prochaines dépendances, et `READY_FOR_NEXT_PROMPT: YES/NO` (NO si un défaut empêche une suite sûre ; ne cache pas les blocages externes). Si Git existe, conserve un diff propre et propose un commit local uniquement si le workspace et ses instructions le permettent, jamais un push automatique. Termine par un rapport concis. Ne commence pas le prompt suivant : termine tout ce qui est réalisable dans celui-ci.

## Partie existante

Whisper faster-whisper CPU INT8, `audio_validation.py`, `transcription.py`, `model_slot.py`, archivage vocal Telegram et téléchargement Gmail/WhatsApp sont déjà présents. L'analyse PDF/images promise dans le cahier des charges n'est pas implémentée comme pipeline. Réutilise ces modules, pas de second moteur Whisper.

## Travail à réaliser

1. Ajoute un service d'import volontaire message + fichiers et un pipeline de jobs : validate → extraction → result → classify. Utilise l'API existante pour texte, ajoute endpoints authentifiés pour uploads si nécessaires avec quotas. Pour iPhone propose partage manuel futur (PWA fichier/texte + Raccourci documenté), sans accès automatique au contenu privé.
2. Pour PDF natifs : extraction locale page par page via bibliothèque maintenue compatible (p. ex. PyMuPDF si licence/usage adapté, ou pypdf), contrôle nombre de pages, taille, temps et contenu chiffré ; si texte vide/scanné, rend uniquement les pages nécessaires et lance OCR. Pour images : OCR Tesseract CPU ou solution moins lourde démontrée, langues fra/eng/ara installables ; normalisation orientation/pixels. Aucune dépendance cloud ou vision distante par défaut.
3. Pour audio : exploite le module existant, profils tiny/base/small selon mesures, détection FR/EN/AR ; ne promets pas une précision en darija sans test. Traite audio Gmail/WhatsApp/manuel quand les octets sont réellement accessibles, avec la même politique de téléchargement/suppression et budget 8 Go. Ne retranscris pas un vocal Telegram déjà valide.
4. Sécurise le décodage : limites de taille, pages, pixels et durée, MIME/magic/parseur, rejet archives/exécutables/fichiers protégés non supportés, noms randomisés, temporaires privés nettoyés, traitement isolé sans réseau avec timeout et limites CPU/mémoire/disque (solution Windows/Linux adaptée). Refuse les contenus non sûrs ; ne lance jamais une macro, un script ou une instruction contenue dans un document.
5. Conserve résultat extrait chiffré par propriétaire, provenance fichier/page/minute, confiance/qualité si mesurable, état pending/processing/extracted/partial/missing/failed/unsupported, erreur non sensible et version extraction. Préserve le message original ; pas d'écrasement par l'OCR. Prévois reprocessing idempotent par empreinte/version, téléchargement depuis source autorisée uniquement, expiration média, consentement et suppression en cascade.
6. Connecte les résultats à la classification et aux brouillons/rappels uniquement si contenu suffisamment fiable ; les cas partiels/incertains signalent « À vérifier », jamais de fait inventé. Donne la provenance à l'interface. Respecte le slot IA lourd partagé, file et timeouts ; mesures de latence et RAM.
7. Crée fixtures artificielles FR/EN/AR (PDF avec texte, PDF scanné, PNG avec date, court vocal), fichier corrompu, surdimensionné, MIME incohérent, mot de passe, fuite inter-utilisateur, injection textuelle et interruption de job. Le test sans binaire OCR doit vérifier l'état indisponible, pas un faux résultat. Si possible mesure CER/WER sur audio/OCR synthétiques avec vérités terrain ; mentionne corpus limité.

## Critères de sortie

- Extraction réelle au moins d'un PDF texte, d'une image/PDF scanné lorsque moteur installé, et audio court lorsqu'un modèle est disponible ; sinon prérequis exact et simulations distinctes.
- Les utilisateurs voient résultat, source, état et incertitude sans perte du contenu original.
- Tests sécurité des fichiers, ownership, reprise et budget vérifiable.


---

# PROMPT 05 — Améliorer le classificateur et apprendre des corrections utilisateur

## Contrat d'exécution commun (obligatoire)

Tu travailles directement dans le **dépôt existant SmartNotify AI**, sur le chantier ci-dessous. Agis comme ingénieur senior : inspecte, fais les changements réels, exécute les validations et corrige les erreurs dans la même session jusqu'à atteindre les critères. Ne te limite pas à proposer du code, à expliquer ou à donner un plan. Ne réinitialise pas le dépôt ; respecte les modifications existantes. Lis d'abord les éventuels AGENTS.md, `README.md`, `docs/PROJECT_CONTEXT.md`, `docs/PROGRESS.md`, `docs/TEST_RESULTS.md` et le bilan du prompt précédent. Vérifie les chemins et versions réels : adapte les noms proposés au code existant. N'écrase ni les modifications non commitées ni les données.

**Autonomie :** prends les décisions techniques raisonnables et documente-les, sans demander des validations intermédiaires pour les actions locales non destructives. Si une sous-tâche nécessite une permission fournisseur, un secret, un smartphone, de l'argent, une publication ou un envoi réel, ne l'invente pas et ne contourne rien : fais les autres sous-tâches, prépare un test simulé et une procédure précise, puis signale le blocage à la fin. Ne publie/push/déploie, ne lis de nouvelles données privées, ne transfère de données réelles et n'envoie aucun message de test réel sans autorisation explicite. Aucun secret, contenu privé, base, sauvegarde, fichier .local ou logs sensibles dans Git, les artefacts, les rapports ou la réponse. Utilise des fixtures fictives et une base isolée. Ne teste jamais en modifiant la base réelle.

**Périmètre :** Gmail, Telegram (bot dédié et associé), WhatsApp Business via API officielle, LinkedIn uniquement via notifications Gmail (pas de DM absent inventé) ; import volontaire via iPhone ; Instagram exclu. IA = brouillons modifiables, jamais d'envoi autonome ; Gmail peut envoyer uniquement sur confirmation humaine explicite du texte exact, du destinataire et du compte, avec permission distincte. Pour les autres canaux, copie du brouillon tant qu'un envoi sûr et officiellement permis n'est pas démontré. Les rappels personnels autorisés sont distincts des réponses. PC Windows 8 Go RAM sans GPU ; un job IA lourd à la fois. Cible finale : PWA iPhone/Android, backend hébergé et indépendant du PC. Aucun accès intrusif aux notifications ou conversations privées.

**Fin de chaque chantier :** tests ciblés + régression adaptée (suite backend complète, et frontend/Node si présent) réellement exécutés, correction de tout échec introduit, aucune assertion de succès non vérifiée. Mets à jour `docs/PROGRESS.md`, `docs/PROJECT_CONTEXT.md` si décision et `docs/TEST_RESULTS.md` (date, commandes, résultats, réel/simulé, limites). Crée ou mets à jour `docs/continuation/STATUS.md` avec le numéro, critères PASS/FAIL/BLOQUÉ, fichiers, migrations/rollback, commandes de démarrage et de tests, risques, prochaines dépendances, et `READY_FOR_NEXT_PROMPT: YES/NO` (NO si un défaut empêche une suite sûre ; ne cache pas les blocages externes). Si Git existe, conserve un diff propre et propose un commit local uniquement si le workspace et ses instructions le permettent, jamais un push automatique. Termine par un rapport concis. Ne commence pas le prompt suivant : termine tout ce qui est réalisable dans celui-ci.

## Partie existante

`classification.py` : TF-IDF mots/caractères + LogisticRegression avec exemples TSV synthétiques et seuil validation ; `classification_worker.py` : jobs, VIP, priorité manuelle ; `history.py` / API : `PATCH /messages/{id}/priority`, `POST /feedback`. Le rapport historique : 21/21 synthétiques, mais 217/354 = ~61 % « À vérifier » en historique non étiqueté. Ce dernier chiffre ne mesure pas l'accuracy réelle. Le stockage du feedback ne prouve pas le réentraînement personnalisé.

## Travail à réaliser

1. Reproduis le baseline par classe, langue, source ; versionne paramètres, seed, hash des données, seuils, schéma des features. Sépare importance, urgence, action attendue, contenu disponible ; ajoute des scénarios FR/EN/AR/darija/translittération, messages courts, promotions, recrutements, PFE/réunions, WhatsApp fictifs et OCR/transcription incertaines, sans utiliser mes conversations privées. Étiquette uniquement des cas synthétiques maîtrisés ou corrections volontaires.
2. Crée des APIs/pages backend de préférences, contacts et entreprises VIP, mots/règles personnels, langue/fuseau, et liste de cas à annoter. Privilégie règles transparentes, vérification du propriétaire, pas de prise de risque sur P1. Une correction doit enregistrer ancienne et nouvelle catégorie, modèle, timestamp, source, consentement de réutilisation et garder la décision manuelle prioritaire. Évite que feedback et PATCH divergent ; traite l'édition de préférence sans effacer l'historique.
3. Implémente entraînement/versionnement par utilisateur opt-in, lots de feedback validés, seuil minimal de diversité/exemples avant entraînement ; en dessous, applique une personnalisation par règles explicables. Ne fais pas apprendre le modèle d'un utilisateur à partir de données d'un autre. Propose comparaison logreg vs SGDClassifier seulement si utile. Conserve l'artéfact privé authentifié/chiffré avec manifest et rollback ; ne désérialise jamais un pickle/joblib non fiable. Ne mets pas les labels privés dans Git/DVC/CI.
4. Évalue baseline et candidat sur jeux réservés (split par fil/expéditeur/période et langue ; pas de fuite train/test), métriques précision/rappel/F1 macro, rappel P1, faux négatifs P1, matrice de confusion avec review, couverture/abstention et qualité à couverture comparable. Ne baisse pas juste le seuil pour obtenir moins de review ; explicite les coûts et critères de promotion, n'active pas un candidat qui dégrade le rappel P1 sans décision explicite. Teste modèle absent/incompatible et fallback au baseline. Les métriques sur historiques non étiquetés restent des taux, pas l'accuracy.
5. Reclassification sélective/versionnée des cas non corrigés à l'arrivée d'une meilleure extraction ou d'un modèle validé ; conserve historique/explication. Détecte conflit règles/VIP et manque de données, garde review. LinkedIn classe l'événement, score significatif distinct de confiance sur contenu ; aucun brouillon si DM absent.
6. Expose indicateurs de qualité et version modèle via API propriétaire, statut « pas assez de corrections », commande d'entraînement offline et rollback. Préserve compatibilité du classifieur Apps Script transitoire ; en cas d'impossibilité, marque exactement la version et les limites, pas de fausse synchronisation de préférences privées.

## Critères de sortie

- Démonstration fictive : corriger plusieurs messages, entraîner un candidat ou appliquer des règles si volume insuffisant, classer un message inédit, comparer et revenir en arrière ; tests isolation, non-écrasement, opt-out.
- Rapport reproductible avant/après et limites : aucune performance réelle promise sans labels réels.
- P1 reste protégé et « À vérifier » continue à exister.


---

# PROMPT 06 — Étendre l'assistant IA, sans jamais lui donner le pouvoir d'envoyer

## Contrat d'exécution commun (obligatoire)

Tu travailles directement dans le **dépôt existant SmartNotify AI**, sur le chantier ci-dessous. Agis comme ingénieur senior : inspecte, fais les changements réels, exécute les validations et corrige les erreurs dans la même session jusqu'à atteindre les critères. Ne te limite pas à proposer du code, à expliquer ou à donner un plan. Ne réinitialise pas le dépôt ; respecte les modifications existantes. Lis d'abord les éventuels AGENTS.md, `README.md`, `docs/PROJECT_CONTEXT.md`, `docs/PROGRESS.md`, `docs/TEST_RESULTS.md` et le bilan du prompt précédent. Vérifie les chemins et versions réels : adapte les noms proposés au code existant. N'écrase ni les modifications non commitées ni les données.

**Autonomie :** prends les décisions techniques raisonnables et documente-les, sans demander des validations intermédiaires pour les actions locales non destructives. Si une sous-tâche nécessite une permission fournisseur, un secret, un smartphone, de l'argent, une publication ou un envoi réel, ne l'invente pas et ne contourne rien : fais les autres sous-tâches, prépare un test simulé et une procédure précise, puis signale le blocage à la fin. Ne publie/push/déploie, ne lis de nouvelles données privées, ne transfère de données réelles et n'envoie aucun message de test réel sans autorisation explicite. Aucun secret, contenu privé, base, sauvegarde, fichier .local ou logs sensibles dans Git, les artefacts, les rapports ou la réponse. Utilise des fixtures fictives et une base isolée. Ne teste jamais en modifiant la base réelle.

**Périmètre :** Gmail, Telegram (bot dédié et associé), WhatsApp Business via API officielle, LinkedIn uniquement via notifications Gmail (pas de DM absent inventé) ; import volontaire via iPhone ; Instagram exclu. IA = brouillons modifiables, jamais d'envoi autonome ; Gmail peut envoyer uniquement sur confirmation humaine explicite du texte exact, du destinataire et du compte, avec permission distincte. Pour les autres canaux, copie du brouillon tant qu'un envoi sûr et officiellement permis n'est pas démontré. Les rappels personnels autorisés sont distincts des réponses. PC Windows 8 Go RAM sans GPU ; un job IA lourd à la fois. Cible finale : PWA iPhone/Android, backend hébergé et indépendant du PC. Aucun accès intrusif aux notifications ou conversations privées.

**Fin de chaque chantier :** tests ciblés + régression adaptée (suite backend complète, et frontend/Node si présent) réellement exécutés, correction de tout échec introduit, aucune assertion de succès non vérifiée. Mets à jour `docs/PROGRESS.md`, `docs/PROJECT_CONTEXT.md` si décision et `docs/TEST_RESULTS.md` (date, commandes, résultats, réel/simulé, limites). Crée ou mets à jour `docs/continuation/STATUS.md` avec le numéro, critères PASS/FAIL/BLOQUÉ, fichiers, migrations/rollback, commandes de démarrage et de tests, risques, prochaines dépendances, et `READY_FOR_NEXT_PROMPT: YES/NO` (NO si un défaut empêche une suite sûre ; ne cache pas les blocages externes). Si Git existe, conserve un diff propre et propose un commit local uniquement si le workspace et ses instructions le permettent, jamais un push automatique. Termine par un rapport concis. Ne commence pas le prompt suivant : termine tout ce qui est réalisable dans celui-ci.

## Partie existante

`gmail_drafts.py` utilise Qwen2.5 1.5B quantifié via Ollama ; `gmail_delivery.py`, `history_api.py` et `draft_review.html` gèrent l'édition/approbation/envoi Gmail. Le module de détection de rappels est centré sur Gmail. Ces mécanismes sont à préserver, pas à réécrire intégralement.

## Travail à réaliser

1. Generalise un service de brouillon aux textes autorisés Telegram, WhatsApp Business et imports, et LinkedIn seulement si aperçu réellement exploitable. Prends contexte authentique et borné du fil et résultats fiables des pièces jointes (provenance), langue et ton choisis ; pas d'historique inventé ni accès arbitraire. Conserve Qwen et le slot modèle, sortie structurée validée, timeouts/erreurs, retry de génération borné, option régénérer une version sans écraser un brouillon relu.
2. Détecte spam, no-reply, messages informatifs, contexte manquant ou injection dans message/OCR, et refuse le brouillon si nécessaire. Traite le contenu fournisseur comme données non fiables. Le modèle ne détient aucune capacité d'envoi, secret, URL arbitraire ou action externe. N'invente jamais dates, disponibilité, engagements, faits, fichiers lus ou destinataires. Propose si utile une question de clarification. Tests FR/EN/AR/darija et cas adversariaux synthétiques.
3. Étends l'API de liste/détail de brouillons à tous canaux et ajoute copie, désactivation, édition/version, régénération et motifs de non-génération. Préserve l'envoi Gmail manuel : texte exact + version + compte + destinataire + conversation confirmés, autorisation séparée, invalidation dès modification, verrou et clé idempotente, expiration confirmation, inconnue après timeout sans retry aveugle. Confirme que seuls appels humains autorisés conduisent à un send_request. Pour autres canaux : copie seulement (pas de nouveau service d'envoi dans MVP). Ajoute tests de double clic, course d'édition et destinataire modifié ; faux fournisseur par défaut.
4. Généralise extraction de tâches (répondre, devoir, entretien, réunion, RDV, échéance) aux contenus textuels et extractions fiables. Distingue date d'événement et heure d'alerte. Gère ambiguïtés, négation, annulations/reports, dates citées, référence au fuseau et dates passées. Pas de rendez-vous inventé. Expose la preuve, création manuelle, confirmation, édition, traitement/annulation, export ICS sans fuite et sans HTML actif.
5. Centralise le modèle de rappel canonique et ses états (appliquer la solution du prompt 02, éviter deux livreurs) ; ne crée pas un second planner concurrent. Définis des préférences d'alerte et des notifications de nouveau P1 distinctes. Les dates ambiguës exigent confirmation ; les rappels clairs suivent les préférences de consentement.
6. Vérifie charge CPU, un traitement lourd à la fois et dégradation si Ollama absent. Logs techniques sans texte privé ; API documentée.

## Critères de sortie

- Parcours fictif de chaque canal : texte → classification → brouillon si justifié → édition/copie, tâche et rappel si justifiés.
- Gmail expédition simulée uniquement sur action explicite et version valide ; zéro expédition par worker/LLM.
- Cas date ambiguë/non disponible, injection, modèle indisponible et échec livraison traités.


---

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


---

# PROMPT 08 — Transformer le dashboard en application installable et notifications personnelles

## Contrat d'exécution commun (obligatoire)

Tu travailles directement dans le **dépôt existant SmartNotify AI**, sur le chantier ci-dessous. Agis comme ingénieur senior : inspecte, fais les changements réels, exécute les validations et corrige les erreurs dans la même session jusqu'à atteindre les critères. Ne te limite pas à proposer du code, à expliquer ou à donner un plan. Ne réinitialise pas le dépôt ; respecte les modifications existantes. Lis d'abord les éventuels AGENTS.md, `README.md`, `docs/PROJECT_CONTEXT.md`, `docs/PROGRESS.md`, `docs/TEST_RESULTS.md` et le bilan du prompt précédent. Vérifie les chemins et versions réels : adapte les noms proposés au code existant. N'écrase ni les modifications non commitées ni les données.

**Autonomie :** prends les décisions techniques raisonnables et documente-les, sans demander des validations intermédiaires pour les actions locales non destructives. Si une sous-tâche nécessite une permission fournisseur, un secret, un smartphone, de l'argent, une publication ou un envoi réel, ne l'invente pas et ne contourne rien : fais les autres sous-tâches, prépare un test simulé et une procédure précise, puis signale le blocage à la fin. Ne publie/push/déploie, ne lis de nouvelles données privées, ne transfère de données réelles et n'envoie aucun message de test réel sans autorisation explicite. Aucun secret, contenu privé, base, sauvegarde, fichier .local ou logs sensibles dans Git, les artefacts, les rapports ou la réponse. Utilise des fixtures fictives et une base isolée. Ne teste jamais en modifiant la base réelle.

**Périmètre :** Gmail, Telegram (bot dédié et associé), WhatsApp Business via API officielle, LinkedIn uniquement via notifications Gmail (pas de DM absent inventé) ; import volontaire via iPhone ; Instagram exclu. IA = brouillons modifiables, jamais d'envoi autonome ; Gmail peut envoyer uniquement sur confirmation humaine explicite du texte exact, du destinataire et du compte, avec permission distincte. Pour les autres canaux, copie du brouillon tant qu'un envoi sûr et officiellement permis n'est pas démontré. Les rappels personnels autorisés sont distincts des réponses. PC Windows 8 Go RAM sans GPU ; un job IA lourd à la fois. Cible finale : PWA iPhone/Android, backend hébergé et indépendant du PC. Aucun accès intrusif aux notifications ou conversations privées.

**Fin de chaque chantier :** tests ciblés + régression adaptée (suite backend complète, et frontend/Node si présent) réellement exécutés, correction de tout échec introduit, aucune assertion de succès non vérifiée. Mets à jour `docs/PROGRESS.md`, `docs/PROJECT_CONTEXT.md` si décision et `docs/TEST_RESULTS.md` (date, commandes, résultats, réel/simulé, limites). Crée ou mets à jour `docs/continuation/STATUS.md` avec le numéro, critères PASS/FAIL/BLOQUÉ, fichiers, migrations/rollback, commandes de démarrage et de tests, risques, prochaines dépendances, et `READY_FOR_NEXT_PROMPT: YES/NO` (NO si un défaut empêche une suite sûre ; ne cache pas les blocages externes). Si Git existe, conserve un diff propre et propose un commit local uniquement si le workspace et ses instructions le permettent, jamais un push automatique. Termine par un rapport concis. Ne commence pas le prompt suivant : termine tout ce qui est réalisable dans celui-ci.

## Objectif

Rendre l'expérience téléphone mobile praticable, avec backend de production à venir. L'iPhone ne peut pas lire les notifications privées d'autres apps ; la PWA doit centraliser le contenu reçu via les sources autorisées et les imports manuels. Vérifie au moment du chantier les exigences officielles Safari/iOS et Web Push ; ne promets pas le background navigateur illimité.

## Travail à réaliser

1. Ajoute manifest PWA, icônes originales, start_url/scope, service worker, mise à jour et guide « Ajouter à l'écran d'accueil » iOS / Android. Hors ligne : cache uniquement shell/assets non privés, aucun cache des messages/jetons/pièces jointes par défaut, effacer l'état privé au logout et distinguer réseau indisponible. Service worker ne doit pas lancer d'envoi. Prépare upload de fichiers depuis mobile et instructions de partage/Raccourci iOS sans supposer Web Share Target universel.
2. Implémente souscription Web Push au choix de l'utilisateur (permission après interaction), endpoint authentifié abonnement/désabonnement, endpoint owner-bound, clés VAPID en secrets serveur uniquement, validation endpoints et prévention SSRF vers réseau privé, révocation/purge des souscriptions expirées, traitement 404/410/429. Simule l'expédition par défaut. Notification par défaut minimale « Nouveau message important / rappel SmartNotify » sans contenu sensible sur écran verrouillé ; accès au détail après session.
3. Ajoute outbox de livraison persistante et scheduler qui s'appuie sur rappels existants et événements P1, idempotence stable, accusés disponibles, retries bornés seulement quand sûrs, unknown distinct du reçu/lu, préférence canal/heure silencieuse, pause et priorité. Une désactivation/annulation confirmée doit prévaloir. Distingue acceptation du service push et affichage téléphone. Ne garantis pas livraison exacte ni notifications si l'hébergement est arrêté.
4. Gmail self-reminders et Apps Script hérités : conserve la solution transitoire du prompt 02, puis prévoit migration du livreur vers le serveur central. Pas de double livraison involontaire : un seul propriétaire de programmation et politique explicite de fallback, déduplication et activation. À ce stade pas de changement réel des triggers Google.
5. Ajoute dans l'UI paramètres, état de connexion, notifications activées/refusées/non supportées, aide installation et mode test simulé. Tests frontend/service worker/API, fake service push, répétition, pause, annulation, permissions refusées et données privées absentes du cache.
6. Teste build PWA en environnement HTTPS de test local si possible, audite manifest, écran mobile et mode offline. Si aucun iPhone physique autorisé ni endpoint hébergé, fournis la procédure de recette réelle sans déclarer l'installation/push iOS vérifié.

## Critères de sortie

- Manifest/service worker fonctionnels en simulation/navigateur et API de souscription isolée ; tests de confidentialité.
- Un rappel de test entraîne une seule tentative de push simulée et aucune après annulation.
- Guide iPhone concret + limites et prérequis de HTTPS et backend 24/7 clairement exposés.


---

# PROMPT 09 — Sécuriser l'application avant toute exposition et préparer l'authentification depuis le téléphone

## Contrat d'exécution commun (obligatoire)

Tu travailles directement dans le **dépôt existant SmartNotify AI**, sur le chantier ci-dessous. Agis comme ingénieur senior : inspecte, fais les changements réels, exécute les validations et corrige les erreurs dans la même session jusqu'à atteindre les critères. Ne te limite pas à proposer du code, à expliquer ou à donner un plan. Ne réinitialise pas le dépôt ; respecte les modifications existantes. Lis d'abord les éventuels AGENTS.md, `README.md`, `docs/PROJECT_CONTEXT.md`, `docs/PROGRESS.md`, `docs/TEST_RESULTS.md` et le bilan du prompt précédent. Vérifie les chemins et versions réels : adapte les noms proposés au code existant. N'écrase ni les modifications non commitées ni les données.

**Autonomie :** prends les décisions techniques raisonnables et documente-les, sans demander des validations intermédiaires pour les actions locales non destructives. Si une sous-tâche nécessite une permission fournisseur, un secret, un smartphone, de l'argent, une publication ou un envoi réel, ne l'invente pas et ne contourne rien : fais les autres sous-tâches, prépare un test simulé et une procédure précise, puis signale le blocage à la fin. Ne publie/push/déploie, ne lis de nouvelles données privées, ne transfère de données réelles et n'envoie aucun message de test réel sans autorisation explicite. Aucun secret, contenu privé, base, sauvegarde, fichier .local ou logs sensibles dans Git, les artefacts, les rapports ou la réponse. Utilise des fixtures fictives et une base isolée. Ne teste jamais en modifiant la base réelle.

**Périmètre :** Gmail, Telegram (bot dédié et associé), WhatsApp Business via API officielle, LinkedIn uniquement via notifications Gmail (pas de DM absent inventé) ; import volontaire via iPhone ; Instagram exclu. IA = brouillons modifiables, jamais d'envoi autonome ; Gmail peut envoyer uniquement sur confirmation humaine explicite du texte exact, du destinataire et du compte, avec permission distincte. Pour les autres canaux, copie du brouillon tant qu'un envoi sûr et officiellement permis n'est pas démontré. Les rappels personnels autorisés sont distincts des réponses. PC Windows 8 Go RAM sans GPU ; un job IA lourd à la fois. Cible finale : PWA iPhone/Android, backend hébergé et indépendant du PC. Aucun accès intrusif aux notifications ou conversations privées.

**Fin de chaque chantier :** tests ciblés + régression adaptée (suite backend complète, et frontend/Node si présent) réellement exécutés, correction de tout échec introduit, aucune assertion de succès non vérifiée. Mets à jour `docs/PROGRESS.md`, `docs/PROJECT_CONTEXT.md` si décision et `docs/TEST_RESULTS.md` (date, commandes, résultats, réel/simulé, limites). Crée ou mets à jour `docs/continuation/STATUS.md` avec le numéro, critères PASS/FAIL/BLOQUÉ, fichiers, migrations/rollback, commandes de démarrage et de tests, risques, prochaines dépendances, et `READY_FOR_NEXT_PROMPT: YES/NO` (NO si un défaut empêche une suite sûre ; ne cache pas les blocages externes). Si Git existe, conserve un diff propre et propose un commit local uniquement si le workspace et ses instructions le permettent, jamais un push automatique. Termine par un rapport concis. Ne commence pas le prompt suivant : termine tout ce qui est réalisable dans celui-ci.

## Contexte

Le backend démo fonctionne actuellement sur 127.0.0.1, jetons opaques, Argon2id, chiffrement Fernet et coffre DPAPI Windows. `docs/SECURITY_SCOPE.md` interdit sa publication en l'état. Traite ce chantier comme une porte de sécurité : pas de lien public avant validation.

## Travail à réaliser

1. Menace/modèle de risques concret (propriétaire, comptes liés, tokens fournisseurs, contenu, médias, fichiers, prompt injection, webhooks, push et scheduler). Vérifie ownership sur chaque route/objet imbriqué (IDOR), auth, sessions, réauthentification avant actions sensibles, rotation/révocation ; mot de passe Argon2id existant, durcissement login, MFA adapté (p. ex. TOTP avec recovery codes chiffrés/hachés selon sensibilité), limitation distribuable au niveau du reverse proxy/app, audit sans données sensibles. Compte démo/clé par défaut impossibles en mode production.
2. Auth web même origine : cookie session HttpOnly/Secure/SameSite approprié, protection CSRF pour mutations, expiration/révocation, CSP, HSTS en HTTPS, no-store privé, CORS allowlist précise, headers et contrôle redirections. Préserve outils locaux existants et documente la transition du frontend. Pas de token durable en localStorage ni URL.
3. Gmail OAuth web (PKCE, state signé/opaque à usage unique, durée, callback HTTPS exact, association session/compte, consentement et vérification identité, stockage chiffré des refresh tokens) en réutilisant modules Gmail existants. Sépare gmail.readonly / gmail.send, scopes minimaux et activation envoi désactivée tant que non autorisée. Pas de secret/prompt d'identifiants dans frontend ou dans logs. Documente console Google et exigences de vérification de scopes/app, vérifie la doc officielle à l'exécution. L'ancien client desktop reste compatible.
4. Telegram bot et WhatsApp Business : configuration server-side, association authentifiée, rotation et révocation, secret webhook, signature brute avant traitement, body limit, timing comparison, replays, HTTPS et endpoint dédié. Pas de lecture/envoi via comptes personnels. Revalide transport Push/Apps Script, SSRF (URLs médias, push) et limites quotas.
5. Migration de la gestion des clés : n'exporte jamais la clé DPAPI en clair dans un ZIP ; utilise `SMARTNOTIFY_DATA_KEYS`/gestionnaire de secrets sur Linux, rotation testée, copie de données chiffrée uniquement après consentement et procédure locale. Separation clé/données, chiffrement au repos/en transit, comptes Linux non root, backups chiffrés, restauration sur copie ; aucun effacement de l'historique réel.
6. Implémente paramètres de rétention et opt-out, export privé authentifié et suppression explicite avec confirmation (base/objets/artefacts ML, calendrier sauvegardes et révocation), journaux minimisés. Les données de Google Sheets transitoire ne sont pas une base privée chiffrée de production ; gérer leur purge/transition avec accord. Pas de transfert externe de contenu pour l'IA.
7. Tests menace : accès inter-user, CSRF/XSS, session expirée, login brute force, upload oversized/corrompu, prompt injection, callback falsifié, webhook invalide, rebinding/SSRF, rotation clés, rétention/deletion sur fixtures, confirmation d'envoi et double clic. Revue automatique vulnérabilités dépendances / secrets sans publier. Pour défaut critique, corrige avant sortie ou NO.

## Critères de sortie

- Les fonctionnalités sensibles sont testées en mode production simulé et refusent les configurations non sûres.
- Flux OAuth web mocké de bout en bout, procédure réelle et séparation des scopes.
- Matrice des risques corrigés/ouverts ; aucune exposition publique tant qu'un risque critique ou configuration manquante subsiste.


---

# PROMPT 10 — Rendre les traitements fiables, mesurables et reproductibles

## Contrat d'exécution commun (obligatoire)

Tu travailles directement dans le **dépôt existant SmartNotify AI**, sur le chantier ci-dessous. Agis comme ingénieur senior : inspecte, fais les changements réels, exécute les validations et corrige les erreurs dans la même session jusqu'à atteindre les critères. Ne te limite pas à proposer du code, à expliquer ou à donner un plan. Ne réinitialise pas le dépôt ; respecte les modifications existantes. Lis d'abord les éventuels AGENTS.md, `README.md`, `docs/PROJECT_CONTEXT.md`, `docs/PROGRESS.md`, `docs/TEST_RESULTS.md` et le bilan du prompt précédent. Vérifie les chemins et versions réels : adapte les noms proposés au code existant. N'écrase ni les modifications non commitées ni les données.

**Autonomie :** prends les décisions techniques raisonnables et documente-les, sans demander des validations intermédiaires pour les actions locales non destructives. Si une sous-tâche nécessite une permission fournisseur, un secret, un smartphone, de l'argent, une publication ou un envoi réel, ne l'invente pas et ne contourne rien : fais les autres sous-tâches, prépare un test simulé et une procédure précise, puis signale le blocage à la fin. Ne publie/push/déploie, ne lis de nouvelles données privées, ne transfère de données réelles et n'envoie aucun message de test réel sans autorisation explicite. Aucun secret, contenu privé, base, sauvegarde, fichier .local ou logs sensibles dans Git, les artefacts, les rapports ou la réponse. Utilise des fixtures fictives et une base isolée. Ne teste jamais en modifiant la base réelle.

**Périmètre :** Gmail, Telegram (bot dédié et associé), WhatsApp Business via API officielle, LinkedIn uniquement via notifications Gmail (pas de DM absent inventé) ; import volontaire via iPhone ; Instagram exclu. IA = brouillons modifiables, jamais d'envoi autonome ; Gmail peut envoyer uniquement sur confirmation humaine explicite du texte exact, du destinataire et du compte, avec permission distincte. Pour les autres canaux, copie du brouillon tant qu'un envoi sûr et officiellement permis n'est pas démontré. Les rappels personnels autorisés sont distincts des réponses. PC Windows 8 Go RAM sans GPU ; un job IA lourd à la fois. Cible finale : PWA iPhone/Android, backend hébergé et indépendant du PC. Aucun accès intrusif aux notifications ou conversations privées.

**Fin de chaque chantier :** tests ciblés + régression adaptée (suite backend complète, et frontend/Node si présent) réellement exécutés, correction de tout échec introduit, aucune assertion de succès non vérifiée. Mets à jour `docs/PROGRESS.md`, `docs/PROJECT_CONTEXT.md` si décision et `docs/TEST_RESULTS.md` (date, commandes, résultats, réel/simulé, limites). Crée ou mets à jour `docs/continuation/STATUS.md` avec le numéro, critères PASS/FAIL/BLOQUÉ, fichiers, migrations/rollback, commandes de démarrage et de tests, risques, prochaines dépendances, et `READY_FOR_NEXT_PROMPT: YES/NO` (NO si un défaut empêche une suite sûre ; ne cache pas les blocages externes). Si Git existe, conserve un diff propre et propose un commit local uniquement si le workspace et ses instructions le permettent, jamais un push automatique. Termine par un rapport concis. Ne commence pas le prompt suivant : termine tout ce qui est réalisable dans celui-ci.

## Objectif

Préparer un système autonome et maintenable plutôt qu'une collection de fenêtres CMD. Réutilise `jobs.py`, les réservations de travaux, `model_slot.py`, scripts Windows, classification et CI backend existantes.

## Travail à réaliser

1. Supervise en dev et hébergement les processus API, collecteurs Gmail/Telegram, webhook, classification, extraction, brouillons, tâches/rappels/notifications. Démarrage/arrêt propre, heartbeat, health/readiness, cron ou boucle bornée, leases atomiques, reprise de jobs interrompus, retry/exponential backoff, DLQ/état terminal observable, arrêt source révoquée. Évite duplication de pollers et d'ordonnanceurs. Les codes d'envoi incertains restent non réessayés aveuglément.
2. Garantit un unique job IA lourd sur PC et par capacité serveur. Le verrou fichier actuel est local à une machine : si containers multiples, utilise un worker lourd unique ou coordination DB ; n'ajoute pas de stack lourd déraisonnable. Ollama uniquement loopback/réseau privé, modèle préchargé à la demande, déchargement, temps/RAM/disque limités, priorisation équitable, backpressure. Tests crash/lease expirée et simulation charge.
3. Ajoute scripts d'évaluation/retraining reproductibles, dataset schema et artefacts autorisés versionnés, rapport JSON/CSV et modèle card. Utilise MLflow/DVC/Pandera/Evidently en profils optionnels pour la valeur académique si réellement compatibles ; sinon scripts légers + justification et guide d'installation. Pas de contenu privé dans trackers, CI, logs ou dépôt. Ne lance pas Kubernetes, Feast, Prefect ou Grafana par défaut. Vérifie les versions/compatibilités avant installation.
4. CI GitHub Actions : backend tests/lint, Node/Apps Script, frontend lint/typecheck/build/tests, ML déterministe, tests migrations base éphémère, audit dépendances et scan secrets. Permissions minimales ; pas de vrais tokens ou dépôt externe créé. Configure profils Docker reproductibles et non-root, volumes durables, version verrouillée et secrets injectés, compose minimal avec proxy local/dev ; worker séparé, modèles facultatifs. Évalue PostgreSQL hébergé vs SQLite mon-instance ; ne migre pas sans nécessité mais prépare l'adaptateur et tests migrations si multi-processus/scale exige Postgres.
5. Observabilité légère : profondeur de file, latence par opération, last sync, stale source, success/fail/unknown, RAM/CPU, readiness et logs structurés expurgés. Métriques excluent mail/texte/bruit privé. Ajoute runbook alertes/backup/restore/rollback (modèle et code).
6. Benchmark 100 messages artificiels, 1 PDF, image, audio et brouillon : mesures par tâche et peak RAM, latence, comportement sous charge avec UI disponible. Mesure sur environnement accessible ; ne présente pas des mesures cloud comme Windows 8 Go. Simule pannes réseau fournisseur, redémarrage API/worker. N'installe pas tous les services simultanément.

## Critères de sortie

- Un démarrage des processus et un arrêt reproductibles ; workers récupèrent les jobs sans doublons.
- CI et Docker validés localement si disponibles, preuve sinon ; aucun déploiement externe.
- Rapport reproductibilité, coût mémoire, métriques et profils outils optionnels.


---

# PROMPT 11 — Préparer l'hébergement autonome du produit et la migration sécurisée des rappels

## Contrat d'exécution commun (obligatoire)

Tu travailles directement dans le **dépôt existant SmartNotify AI**, sur le chantier ci-dessous. Agis comme ingénieur senior : inspecte, fais les changements réels, exécute les validations et corrige les erreurs dans la même session jusqu'à atteindre les critères. Ne te limite pas à proposer du code, à expliquer ou à donner un plan. Ne réinitialise pas le dépôt ; respecte les modifications existantes. Lis d'abord les éventuels AGENTS.md, `README.md`, `docs/PROJECT_CONTEXT.md`, `docs/PROGRESS.md`, `docs/TEST_RESULTS.md` et le bilan du prompt précédent. Vérifie les chemins et versions réels : adapte les noms proposés au code existant. N'écrase ni les modifications non commitées ni les données.

**Autonomie :** prends les décisions techniques raisonnables et documente-les, sans demander des validations intermédiaires pour les actions locales non destructives. Si une sous-tâche nécessite une permission fournisseur, un secret, un smartphone, de l'argent, une publication ou un envoi réel, ne l'invente pas et ne contourne rien : fais les autres sous-tâches, prépare un test simulé et une procédure précise, puis signale le blocage à la fin. Ne publie/push/déploie, ne lis de nouvelles données privées, ne transfère de données réelles et n'envoie aucun message de test réel sans autorisation explicite. Aucun secret, contenu privé, base, sauvegarde, fichier .local ou logs sensibles dans Git, les artefacts, les rapports ou la réponse. Utilise des fixtures fictives et une base isolée. Ne teste jamais en modifiant la base réelle.

**Périmètre :** Gmail, Telegram (bot dédié et associé), WhatsApp Business via API officielle, LinkedIn uniquement via notifications Gmail (pas de DM absent inventé) ; import volontaire via iPhone ; Instagram exclu. IA = brouillons modifiables, jamais d'envoi autonome ; Gmail peut envoyer uniquement sur confirmation humaine explicite du texte exact, du destinataire et du compte, avec permission distincte. Pour les autres canaux, copie du brouillon tant qu'un envoi sûr et officiellement permis n'est pas démontré. Les rappels personnels autorisés sont distincts des réponses. PC Windows 8 Go RAM sans GPU ; un job IA lourd à la fois. Cible finale : PWA iPhone/Android, backend hébergé et indépendant du PC. Aucun accès intrusif aux notifications ou conversations privées.

**Fin de chaque chantier :** tests ciblés + régression adaptée (suite backend complète, et frontend/Node si présent) réellement exécutés, correction de tout échec introduit, aucune assertion de succès non vérifiée. Mets à jour `docs/PROGRESS.md`, `docs/PROJECT_CONTEXT.md` si décision et `docs/TEST_RESULTS.md` (date, commandes, résultats, réel/simulé, limites). Crée ou mets à jour `docs/continuation/STATUS.md` avec le numéro, critères PASS/FAIL/BLOQUÉ, fichiers, migrations/rollback, commandes de démarrage et de tests, risques, prochaines dépendances, et `READY_FOR_NEXT_PROMPT: YES/NO` (NO si un défaut empêche une suite sûre ; ne cache pas les blocages externes). Si Git existe, conserve un diff propre et propose un commit local uniquement si le workspace et ses instructions le permettent, jamais un push automatique. Termine par un rapport concis. Ne commence pas le prompt suivant : termine tout ce qui est réalisable dans celui-ci.

## Objectif

L'application cible doit fonctionner sur iPhone même quand le PC Windows est éteint. Un Apps Script Gmail seul ne fournit pas Telegram, WhatsApp, OCR, modèles IA ni toute la PWA. La cible choisie est un backend unique hébergé toujours actif, avec API, workers/scheduler, stockage persistant, HTTPS et IA CPU. Ne crée pas de compte payant ni ne publie un service sans accord.

## Travail à réaliser

1. Inspecte les profils du prompt 10 et les exigences sécurité du prompt 09. Propose deux options d'hébergement compatibles CPU/RAM, stockage durable et coût/quotas vérifiés sur sites officiels au moment du choix (pas de prix inventé), recommande une architecture minimale viable et estime sans promesse le besoin mémoire à partir des benchmarks. Un hébergement qui s'endort ne satisfait pas l'objectif 24/7 ; mentionne ce compromis. Aucun achat.
2. Configure fichiers IaC/config de déploiement portables (Compose, proxy HTTPS, processus API/worker, healthchecks, volumes, modèle IA, backups). Privilégie même origine frontend/API, authentification et routes webhook limitées ; ne publie pas Ollama, SQLite, admin ou services de diagnostic privés. Prépare secrets runtime séparés, variables exemples, HTTPS, sauvegardes/restauration, quotas et limites, migrations reproductibles et rollback. Si Postgres choisi, exécute tests compatibilité/migration dans conteneur de test ; conserve SQLite dev.
3. Script/guide de migration depuis Windows : snapshot cohérent (sans inclure logs, backups inutiles, .venv, JSON OAuth), contrôle intégrité et compteurs, clés fournies par canal sûr distinct (jamais en ligne de commande/log), essai restauration sur base fictive ; choix explicite historique existant vs départ neuf. Consentement obligatoire avant transfert d'historique réel ou clés. Reconnexion OAuth desktop→web avec consentement si nécessaire ; pas de portage aveugle de credentials.
4. Serveur devient source canonique des rappels. Prépare une bascule contrôlée de l'ancienne exécution PC et du Google Apps Script : exporter/réconcilier identifiants et versions, importer les annulations/états delivered/unknown, suspendre l'ancien livreur avec ACK, vérifier serveur, puis activer le nouveau ; rollback sans double envoi. Pas de suppression des anciens historiques ou scripts avant confirmation. Simule extinction du PC/lanceurs et montre que le stack indépendant traite les fixtures. Gmail + PWA notification, règle single delivery ; si fournisseur push absent, garde fallback consenti seulement.
5. Prépare une checklist d'activation réelle depuis mobile : domaine/HTTPS, compte SmartNotify, Google OAuth callback, bot Telegram, Meta Business test + webhook officiel, consentements, PWA install, notifications, tests synthétiques et coût. En environnement local isolé, valide le démarrage depuis zéro, persistance après restart, appel webhook simulé et traitement autonome.
6. Si l'utilisateur a déjà accordé explicitement hébergement, coût, fournisseur et publication, déploie seulement dans le périmètre autorisé après tests sécurité, action non destructrice et validation de secrets. Sinon termine la préparation et livre instructions avec les choix/permissions manquants ; ne bloque pas la préparation de recette.

## Critères de sortie

- Stack reproductible et simulation PC arrêté ; persistance et rollback validés.
- Déploiement réel uniquement s'il a été explicitement autorisé ; URL réelle uniquement si testée, sinon état « prêt au déploiement ».
- Un seul planificateur et livreur après migration, pas de fuite des clés ou de données.


---

# PROMPT 12 — Valider le projet de bout en bout et livrer une V1 honnêtement testée

## Contrat d'exécution commun (obligatoire)

Tu travailles directement dans le **dépôt existant SmartNotify AI**, sur le chantier ci-dessous. Agis comme ingénieur senior : inspecte, fais les changements réels, exécute les validations et corrige les erreurs dans la même session jusqu'à atteindre les critères. Ne te limite pas à proposer du code, à expliquer ou à donner un plan. Ne réinitialise pas le dépôt ; respecte les modifications existantes. Lis d'abord les éventuels AGENTS.md, `README.md`, `docs/PROJECT_CONTEXT.md`, `docs/PROGRESS.md`, `docs/TEST_RESULTS.md` et le bilan du prompt précédent. Vérifie les chemins et versions réels : adapte les noms proposés au code existant. N'écrase ni les modifications non commitées ni les données.

**Autonomie :** prends les décisions techniques raisonnables et documente-les, sans demander des validations intermédiaires pour les actions locales non destructives. Si une sous-tâche nécessite une permission fournisseur, un secret, un smartphone, de l'argent, une publication ou un envoi réel, ne l'invente pas et ne contourne rien : fais les autres sous-tâches, prépare un test simulé et une procédure précise, puis signale le blocage à la fin. Ne publie/push/déploie, ne lis de nouvelles données privées, ne transfère de données réelles et n'envoie aucun message de test réel sans autorisation explicite. Aucun secret, contenu privé, base, sauvegarde, fichier .local ou logs sensibles dans Git, les artefacts, les rapports ou la réponse. Utilise des fixtures fictives et une base isolée. Ne teste jamais en modifiant la base réelle.

**Périmètre :** Gmail, Telegram (bot dédié et associé), WhatsApp Business via API officielle, LinkedIn uniquement via notifications Gmail (pas de DM absent inventé) ; import volontaire via iPhone ; Instagram exclu. IA = brouillons modifiables, jamais d'envoi autonome ; Gmail peut envoyer uniquement sur confirmation humaine explicite du texte exact, du destinataire et du compte, avec permission distincte. Pour les autres canaux, copie du brouillon tant qu'un envoi sûr et officiellement permis n'est pas démontré. Les rappels personnels autorisés sont distincts des réponses. PC Windows 8 Go RAM sans GPU ; un job IA lourd à la fois. Cible finale : PWA iPhone/Android, backend hébergé et indépendant du PC. Aucun accès intrusif aux notifications ou conversations privées.

**Fin de chaque chantier :** tests ciblés + régression adaptée (suite backend complète, et frontend/Node si présent) réellement exécutés, correction de tout échec introduit, aucune assertion de succès non vérifiée. Mets à jour `docs/PROGRESS.md`, `docs/PROJECT_CONTEXT.md` si décision et `docs/TEST_RESULTS.md` (date, commandes, résultats, réel/simulé, limites). Crée ou mets à jour `docs/continuation/STATUS.md` avec le numéro, critères PASS/FAIL/BLOQUÉ, fichiers, migrations/rollback, commandes de démarrage et de tests, risques, prochaines dépendances, et `READY_FOR_NEXT_PROMPT: YES/NO` (NO si un défaut empêche une suite sûre ; ne cache pas les blocages externes). Si Git existe, conserve un diff propre et propose un commit local uniquement si le workspace et ses instructions le permettent, jamais un push automatique. Termine par un rapport concis. Ne commence pas le prompt suivant : termine tout ce qui est réalisable dans celui-ci.

## Objectif

Effectue la recette complète, corrige réellement les écarts dans le périmètre V1, et remets un produit exploitable avec documentation. Les décisions de suite doivent être fondées sur résultats constatés. Ne certifie pas iPhone réel ni PC éteint en production sans preuve.

## Travail à réaliser

1. Relis la matrice baseline, les 11 bilans et le cahier des charges. Construis une matrice exigence → preuve → résultat → bug/action → statut (réel vérifié/simulation/prêt mais bloqué/non implémenté). Pour tout bug bloquant ou régression accessible, corrige, reteste et mets à jour la preuve. Ne cache pas les tests qui échouent.
2. Recette automatique depuis base fictive propre, puis reprise d'une migration : login, déconnexion et accès interdit autre utilisateur ; Gmail/LinkedIn, Telegram bot associé, WhatsApp webhook signé ; import manuel texte, PDF scan et audio ; dédup/restart ; priorité P1/P2/P3/review, correction et modèle candidat/rollback ; notification LinkedIn sans contenu ; brouillons FR/EN/AR, édition, copie, approbation Gmail et envoi simulé ; aucun envoi autonome ; tâche/rappel ambigu, modification/annulation, fuseaux, scheduler cloud et résultat inconnu ; protection du contenu et suppression sur fixtures. Teste également frontend mobile/desktop, écran étroit, mise à jour PWA/offline, consentement push et panne de modèle/réseau.
3. Exécute backend Pytest, Node Apps Script, frontend lint/typecheck/build/unit/E2E et tests sécurité/dépendances ; benchmarks 100 messages artificiels, mémoire réelle, reprise sans perte et sauvegarde/restore. Ne baisse pas artificiellement les critères, ne neutralise pas de tests. Distingue environnement local, simulation, preuve humaine externe ; liste les plafonds réels et défauts ouverts.
4. Si des comptes de test et un hébergement réel sont explicitement autorisés et disponibles, suis la procédure pilote : se connecter depuis smartphone, autoriser Gmail read-only, envoyer volontairement un message test à un bot Telegram, valider un WhatsApp Business test et LinkedIn via Gmail si possible, importer un PDF/image/audio, corriger une priorité, éditer/copier le brouillon, créer/modifier/annuler un rappel, éteindre le PC de développement (l'utilisateur le fera si nécessaire) puis vérifier nouvelles arrivées et notification unique depuis serveur. Tout envoi Gmail réel de réponse nécessite confirmation spécifique de l'utilisateur sur la version/le compte/destinataire. Si ces prérequis manquent, exécute toutes simulations possibles, fournis le protocole court à faire manuellement et laisse les cases non vérifiées. Aucune collecte non consentie.
5. Crée `docs/RELEASE_CHECKLIST.md`, `docs/USER_GUIDE.md` (PC + iPhone installation/sources/import/inbox/rappels), `docs/DEPLOYMENT.md`, `docs/SECURITY.md`, `docs/ARCHITECTURE_FINAL.md` avec diagrammes Mermaid, `docs/MODEL_CARD.md`, `docs/RECETTE_FINALE.md` et README actualisé. Ajoute un guide dépannage, commandes exactes et coûts conditionnels. Actualise les exigences d'envoi par confirmation, les limites iOS/LinkedIn et le périmètre WhatsApp Business. Ne génère pas de screenshots de données personnelles.
6. Prépare distribution code-only versionnée (sans secrets, .venv, bases, logs, modèles lourds, node_modules ni données personnelles), manifest et guide de lancement. Ne remplace pas le dossier original. Si Git existe, indique état et propose tag/version locale après validation, aucune publication sans consentement.
7. Conclus avec GO / NO-GO production motivé. Le mot « terminé » doit distinguer V1 code/testée, V1 pilote réel et mise en production : un blocage OAuth/Meta/hébergement/iPhone ne doit pas être maquillé en succès. Donne actions manuelles restantes (si aucune alors dis-le) et les améliorations V2, sans entreprendre de chantier non demandé.

## Critères de sortie

- V1 complète sur le périmètre réellement testable, preuves de recette et code/documentation exécutables.
- Aucune faille bloquante connue masquée ; sécurité vérifiée avant GO.
- Vérifications externes non faites listées avec commandes et actions humaines nécessaires, dossier de livraison sans données privées.
