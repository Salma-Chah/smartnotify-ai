# Vérifications effectuées dans l'environnement de ChatGPT

- Code Python présent : **oui**.
- Tests automatisés `python -m pytest -q tests` : **20/20 passent**.
- Véritable moteur `faster-whisper` : **non installé** dans cet environnement.
- Téléchargement de dépendances et du modèle : **bloqué par le réseau de cet environnement**.
- Transcription réelle CPU/INT8 : **pas encore vérifiée**.
- Accès direct à ton PC Windows : **non disponible depuis cette conversation**.
- Les scripts d'installation Windows sont fournis et exécutent leurs vérifications sur le PC seulement après lancement local.

Le script Windows crée `docs/LOCAL_RUN_STATUS.md` avec le bilan mesuré **sur le PC utilisateur**, jamais une réussite supposée.
