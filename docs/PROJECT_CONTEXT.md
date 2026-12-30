# SmartNotify AI — Contexte stable du projet

- Applications : Gmail, Telegram, WhatsApp Business via Cloud API, LinkedIn via notifications Gmail.
- LinkedIn via Gmail ne contient généralement **pas** le contenu d'un DM ; classification possible de l'événement, pas de synthèse ou de brouillon contextuel sur du contenu absent.
- Les réponses sont générées comme **brouillons**, librement modifiables, et l'envoi n'est déclenché que par un **acte explicite de l'utilisateur**, via un connecteur autorisé.
- **Évolution actée vis-à-vis du PDF de cadrage initial (22 nov. 2026) :** le PDF historique interdisait toute fonction d'envoi (FR-18 / NFR-04). Les prompts de construction, le contexte projet et le code implémentent désormais un **envoi Gmail contrôlé** nécessitant un consentement `gmail.send` distinct, une validation de la version exacte du brouillon (invalidée en cas de modification) et une confirmation humaine explicite du destinataire et du compte, sans renvoi automatique en cas d'issue `unknown`. **L'envoi autonome par l'IA reste strictement interdit**, et les autres canaux (Telegram, WhatsApp Business, LinkedIn) restent limités à la copie du brouillon tant qu'un envoi sûr et officiellement permis n'est pas démontré. Les rappels personnels autorisés sont distincts des réponses.
- Le générateur Gmail utilise Qwen2.5 1.5B via Ollama local. Il prépare des brouillons pour les mails récents identifiés comme appelant une réponse. La page `/brouillons` sert à relire le mail, modifier la proposition et valider la version enregistrée.
- Le MVP Whisper reçoit les vocaux via un bot Telegram dédié, dans une conversation privée associée. Le connecteur conserve l’audio et la transcription chiffrés dans l’historique local et affiche le texte dans le terminal.
- Développement Windows 8 Go RAM CPU sans GPU ; le produit final devra fonctionner sur téléphone avec backend hébergé.
- Audio transcrit seulement si la source autorisée fournit le fichier ; pas de collecte intrusive des notifications iOS ou des chats privés personnels WhatsApp.

## Standards Omar à consulter selon le chantier

Références de travail pour Smart Notify AI. Les recommandations s’appliquent selon le besoin du chantier et le contexte du projet.

- [File 32 — Gestion des erreurs, validation et reprise](<C:/Users/PC/Downloads/File 32 — UNIVERSAL ERROR HANDLING, VALIDATION, RESILIENCE AND RECOVERY STANDARD.md>) pour distinguer les pannes temporaires, les erreurs définitives et les envois dont le résultat est incertain. Préserver l’état et éviter les doublons lors d’une reprise.
- [Bibliothèque Omar Project Context Standards](<C:/Users/PC/Downloads/omar-project-context-standards.zip>) avec les fichiers à consulter en priorité
  - **37 — Notifications et messagerie** pour les états de livraison, la déduplication et les annulations.
  - **35 — Intégrations et synchronisation** pour définir quelle version du rappel fait foi entre le PC et Apps Script et propager les modifications.
  - **28 — Observabilité** pour rendre visibles le dernier passage du traitement, les erreurs et les actions de reprise.
  - **33 — Confidentialité et rétention** pour définir la conservation et la suppression des vocaux, transcriptions, brouillons et sauvegardes.

Priorité traitée (Prompt 02 — simulation & protocole vérifiés) : identifiant stable indépendant du sujet (`stable_id`), version monotone, clé de livraison (`X-SmartNotify-Delivery-Key`), machine d'autorité unique (`local` / `handover_to_cloud` / `cloud` / `handover_to_local` / `suspended`), outbox persistant (`reminder_sync_outbox`), tombstones versionnés et blocage explicite des éditions locales non synchronisables quand le cloud est actif sans canal vérifié. Les scénarios modifier/annuler après transfert puis arrêt local et la parité des dates FR/EN/AR (`Africa/Casablanca`) sont validés par tests croisés Python/Node sur horloge figée. Google Apps Script reste une **solution de transition Gmail** ; le pilote réel sur boîte de test attend un accord explicite et un canal privé Google authentifié (cf. `docs/GMAIL_REMINDERS_CLOUD.md`).
