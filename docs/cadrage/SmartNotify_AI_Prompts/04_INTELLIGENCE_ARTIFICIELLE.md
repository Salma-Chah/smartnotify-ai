# PROMPT 04 — Intelligence artificielle, multimodal et Resource Manager

Tu es un ingénieur ML/NLP senior et expert en optimisation CPU. Continue SmartNotify AI dans le **même dépôt**, après validation des étapes 1 à 3. Lis la documentation de projet, le suivi et le code. Préserve les API et les connecteurs.

## Contexte et règles non négociables

SmartNotify analyse les messages accessibles de Gmail, Telegram et WhatsApp Business, et les **notifications email LinkedIn** (souvent sans contenu du DM). Quatre catégories fonctionnelles : P1, P2, P3, « À vérifier ». L'utilisateur peut modifier les brouillons et décider explicitement de leur envoi **dans une étape ultérieure** ; **jamais d'envoi autonome par l'IA**. Développement Windows **8 Go RAM et CPU sans GPU** ; un seul job lourd à la fois. Langues visées : français, anglais et arabe, à évaluer séparément. Ne jamais inventer un contenu manquant.

## A. Extraction multimodale

1. Pipeline de nettoyage des textes : encodage Unicode, signatures/bruits, détection de langue, protection des citations et préservation des métadonnées.
2. PDF natifs : PyMuPDF, extraction par page, aperçu, contrôle pages et taille, gestion des erreurs.
3. Images/PDF scannés : OCR Tesseract activé **uniquement** si nécessaire, limites d'image, suivi d'incertitude et langue OCR.
4. Audios réellement accessibles : faster-whisper `tiny` avec CPU INT8 comme premier candidat ; limitations de taille/durée et test de langues ; statut « transcription incertaine » si qualité faible.
5. Pièces jointes non disponibles : état explicite `content_missing`; n'inventer ni fichier ni transcription.
6. Validation sécurité des uploads : extensions, MIME réel, taille, chemins, fichiers suspects et nettoyage des temporaires.

## B. Classification ML

1. Construire un jeu de données **synthétique** étiqueté P1/P2/P3, avec diversité de sources, de sujets et de langues ; prévoir extension future avec corrections consenties.
2. Définir un baseline **TF-IDF + Logistic Regression** et comparer éventuellement avec **SGDClassifier** pour apprentissage incrémental.
3. Extraire les signaux nécessaires : texte, canal, type de notification, expéditeur, date/heure, verbes d'action, pièce jointe, contact VIP, informations disponibles.
4. Séparer `importance` (P1/P2/P3) de `urgency` (élevée/normale/faible) et du type d'action.
5. Évaluer précision, rappel, F1 par classe, matrice de confusion, faux négatifs P1, performances par langue, taux d'abstention.
6. Attention aux fuites de données : splits par conversation, expéditeur ou période selon cas.

## C. Personnalisation et incertitude

1. Moteur de règles personnalisées source/contact/VIP/entreprise ; **ne pas attribuer un employeur à un expéditeur sans preuve fiable**.
2. Feedback manuel classant différemment le message, stocké avec version modèle et origine ; réentraînement contrôlé sur lots de corrections, comparaison avant/après, rollback possible.
3. Confidence & Risk Engine : calibration des scores si disponible, seuils réglés sur validation et non choisis comme vérité universelle.
4. Mettre « À vérifier » lorsque probabilité insuffisante, contenu incomplet, OCR/audio incertain, signal critique contradictoire.
5. Pour LinkedIn : si l'email est seulement une notification d'un DM, classifier **l'événement** selon type/VIP et non un contenu inconnu. **Aucun brouillon contextuel sans texte pertinent disponible.**
6. Fournir une justification concise et traçable de chaque classement.

## D. Extraction des actions et génération de brouillons

1. Extraire devoirs, entretiens, réunions, réponses attendues, deadlines et contacts ; parser dates, heures, fuseaux avec spaCy/Regex/dateparser ou équivalent léger.
2. Ne pas confirmer une date ambiguë automatiquement ; demander une validation utilisateur avant rappel.
3. Installer/évaluer un petit modèle multilingue quantifié, cible initiale **Qwen2.5 1.5B Instruct Q4**, via Ollama ou moteur CPU compatible ; documenter versions, tailles et RAM réelle.
4. Générer un **brouillon** structuré dans la langue/le ton de l'utilisateur avec contexte **réellement disponible** ; interdire toute action d'envoi depuis le LLM.
5. Le modèle ne doit disposer d'aucun outil lui donnant accès à secrets, fichiers arbitraires ou envoi ; filtrer les injections dans mails/PDF/OCR comme des données non fiables.
6. Tester hallucinations, langues, messages incomplets, instructions malveillantes et demandes sans destinataire fiable.

## E. Smart Resource Manager (8 Go, CPU)

1. `psutil` et contrôles RAM/CPU, file de jobs persistante, **un seul job lourd simultané**.
2. Whisper et LLM lancés séquentiellement, pas simultanément ; chargement à la demande, modèle déchargé ensuite, cache de résultats si utile.
3. Limiter contexte/tokens et ressources, timeouts, priorisation P1, reprise, état d'erreur visible.
4. Tester un lot de messages, un PDF, un audio court, un brouillon et un arrêt brutal ; consigner latence, pic RAM, disponibilité UI.
5. Sans ressources suffisantes : différer le job, afficher un statut, ne pas faire planter l'application.

## Tests, livrables et fin de l'étape

Fournir scripts d'entraînement et d'évaluation, artefacts reproductibles, données synthétiques, tests unitaires/intégration/sécurité, rapports réels avec limites, diagramme de pipeline ML et mesures CPU/RAM sur machine cible si accessible. Mettre à jour `docs/PROJECT_CONTEXT.md` et `docs/PROGRESS.md`. **Ne pas passer à l'étape 5 et ne pas activer d'envoi réel.**
