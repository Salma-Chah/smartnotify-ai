# Sécurité — état réel du premier module Whisper

## Contrôles **implémentés**

- Route de transcription bloquée si `SMARTNOTIFY_API_KEY` est absente ou incorrecte ; comparaison en temps constant avec `hmac.compare_digest`.
- Le connecteur Telegram reçoit les vocaux directs d'un seul chat privé associé. Il ignore les vocaux transférés, les groupes et les autres personnes. Il ne comporte aucune fonction d'envoi.
- Le jeton est saisi de façon masquée ou transmis par l’environnement du processus. L’association est enregistrée pour le compte propriétaire et l’identifiant du chat est chiffré. Le téléchargement est plafonné à 10 Mio.
- Validation d'extension **plus** inspection du conteneur audio via PyAV (pas de confiance dans `Content-Type`).
- Charge utile du fichier bornée à 10 Mio (relecture en chunks de 1 Mio). La requête multipart totale doit aussi être bornée au reverse proxy avant l'exposition en ligne.
- Refus des durées inconnues ou supérieures à 180 secondes.
- Noms de fichiers clients **jamais** utilisés comme chemin disque ; temporaires à noms aléatoires, nettoyés même en cas d'erreur.
- Modèle quantifié CPU INT8, max. 1 transcription simultanée (429 si occupé), gestion mémoire par chargement à la demande.
- Le connecteur Telegram affiche le texte dans son terminal local. Les messages, les transcriptions et les enregistrements archivés sont chiffrés en base. Les journaux de l’API FastAPI ne contiennent aucune transcription.
- L’API d’historique utilise des sessions locales révocables, des requêtes bornées au propriétaire et des contrôles de taille et de fréquence. Le compte de démonstration est isolé dans une base temporaire.
- L’import Gmail utilise une autorisation en lecture seule avec PKCE et `state`. L’envoi nécessite un consentement distinct et une confirmation de la version approuvée et du destinataire. Les jetons OAuth sont chiffrés. La désassociation suspend l’accès Gmail et permet sa révocation.
- Le webhook WhatsApp Business est désactivé par défaut. L’adaptateur vérifie la signature, le compte, le numéro et les identifiants de message. Le téléchargement distant passe par un contrôle du propriétaire, du domaine Meta et de l’empreinte du fichier. Les essais Gmail, LinkedIn et WhatsApp Business utilisent des données fictives.
- Limitation des langues cibles à FR, EN, AR et auto ; avertissement si confiance de détection faible.

## Contrôles **non implémentés / requis avant déploiement public**

- Identité forte de production, MFA, quotas distribués, révocation globale et audit de déploiement.
- Terminaison HTTPS/TLS et limitation stricte du corps de requête au niveau du proxy, anti-DDoS et rate limiting.
- Exécution du décodeur multimédia dans un processus isolé avec limitations du **temps CPU, RAM et disque** ; la durée déclarée par un conteneur peut être inexacte.
- Analyse de dépendances, signature / SBOM, surveillance des vulnérabilités de PyAV/FFmpeg et CTranslate2.
- Vérification du consentement, politiques de rétention, suppression d'historique, isolation des données par utilisateur.
- Accès aux autres conversations Telegram via une session utilisateur, autorisation d’un compte Gmail réel, et mise en service HTTPS du webhook Meta avec gestion des secrets et protections de production.
- Le français a été vérifié sur un vocal réel. Les mesures de précision sur un corpus représentatif et l’évaluation en darija restent à faire.
- Aucune garantie de suppression des buffers internes que la bibliothèque de transcription maintient en mémoire.

**Décision** : l'API de démonstration est destinée uniquement à `127.0.0.1`. Ne pas ouvrir le port sur Internet.
