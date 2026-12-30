# Model Card — SmartNotify AI

## 1. Classificateur de priorité (`tfidf-logreg-v2`)
- **Architecture :** `FeatureUnion(TfidfVectorizer words 1-2 + char_wb 3-5)` + `LogisticRegression(C=8, random_state=14)` + moteur de règles VIP/mots-clés explicables.
- **Entraînement personnalisé :** opt-in strict par utilisateur (`training_opt_in=True`, `>= 6` corrections consenties sur `>= 2` classes), porte anti-régression P1, sérialisation JSON chiffrée Fernet (sans `pickle`), rollback instantané.
- **Évaluation synthétique réservée :** `25/25` (FR 7/7, EN 7/7, AR 7/7, Darija/Arabizi 4/4 ; `p1_recall=1.0`, `p1_false_negatives=0`, `4` review attendus).
- **Limites :** aucune accuracy réelle revendiquée sur messages privés non étiquetés ; les taux observés en historique réel sont des taux de répartition/abstention.

## 2. Transcription audio (`faster-whisper` CPU INT8)
- **Profils :** `tiny` / `base` / `small` sur CPU INT8 (`av<19`), 1 job lourd à la fois (`model_slot`), durée ≤ 180 s, taille ≤ 10 Mio.
- **Limites :** qualité FR/EN vérifiée sur voix synthétiques et un vocal humain FR ; précision darija sur corpus humain non encore mesurée.

## 3. Générateur de brouillons (`qwen2.5:1.5b` via Ollama local)
- **Usage :** rédaction de brouillons modifiables uniquement (`temperature=0`, `num_ctx=2048`, `keep_alive=0`, loopback uniquement).
- **Garde-fous :** aucun outil d'envoi, filtrage prompt injection, refus liens/adresses/no-reply/DM LinkedIn absent.
