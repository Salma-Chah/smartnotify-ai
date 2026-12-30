# Rapport de classification et personnalisation (Prompt 05)

**Date :** 21 décembre 2026  
**Modèle baseline :** `tfidf-logreg-v2` (TF-IDF mots `(1,2)` + caractères `char_wb (3,5)` + LogisticRegression `C=8`, `seed=14`, schéma `words(1,2)+char_wb(3,5)+canal+urgence+action+piece`).

---

## 1. Résultats sur jeu synthétique réservé (`test` split — 25 messages)

> **Avertissement méthodologique :** ces métriques mesurent uniquement la cohérence sur un **jeu synthétique contrôlé** (FR/EN/AR/Darija-Arabizi, Gmail/Telegram/WhatsApp Business). Elles ne constituent **pas** une mesure d'accuracy sur des messages réels non étiquetés (les taux observés sur l'historique réel restent des taux de répartition et d'abstention, jamais une précision réelle sans labels utilisateur).

| Dimension | Exemples | Corrects | « À vérifier » (`review`) | Faux négatifs P1 |
|---|---:|---:|---:|---:|
| **Français (`fr`)** | 7 | 7 | 1 (attendu) | 0 |
| **Anglais (`en`)** | 7 | 7 | 1 (attendu) | 0 |
| **Arabe (`ar`)** | 7 | 7 | 1 (attendu) | 0 |
| **Darija / Arabizi (`dar`)** | 4 | 4 | 1 (attendu) | 0 |
| **Gmail** | 9 | 9 | 0 | 0 |
| **Telegram** | 12 | 12 | 3 (attendus) | 0 |
| **WhatsApp Business** | 4 | 4 | 1 (attendu) | 0 |
| **Total synthétique** | **25** | **25** | **4 (attendus)** | **0** |

---

## 2. Personnalisation opt-in, sécurité et critères de promotion

- **Zéro divergence `PATCH` / `POST /feedback` :** toute correction manuelle (`PATCH /api/v1/messages/{id}/priority` ou `POST /api/v1/feedback`) met à jour `priority` + `priority_manual=True` et enregistre un feedback chiffré avec ancienne/nouvelle priorité, version du modèle, source et consentement explicite `allow_training`.
- **Règles personnelles transparentes & protection P1 :** les règles mots-clés (`GET/PATCH /api/v1/preferences`) et VIP (`GET/POST/DELETE /api/v1/vip/contacts` & `/companies`) s'appliquent avant tout réentraînement. Une règle `P3` en conflit avec une urgence élevée, un contact VIP ou une prédiction `P1` **ne déclasse jamais silencieusement** : elle route vers `À vérifier` (`review`).
- **Entraînement isolé par utilisateur (opt-in strict) :**
  - Désactivé par défaut (`training_opt_in=False` → statut `opt_out`).
  - Seuil minimal avant entraînement : `>= 6` corrections consenties sur `>= 2` classes distinctes (sinon statut `insufficient_data`, règles explicables actives).
  - **Porte de promotion P1 :** un candidat qui dégrade `p1_recall` sur le jeu de référence est automatiquement rejeté (`rejected_p1_regression`).
  - **Sérialisation sûre sans `pickle`/`joblib` :** le modèle personnalisé est sérialisé en JSON pur (`smartnotify-linear-json-v1`), chiffré Fernet par propriétaire dans `preferences`, avec manifeste et rollback instantané (`POST /api/v1/classification/rollback` ou `classify_history.py --rollback`). Tout artefact manquant ou corrompu bascule automatiquement vers le baseline.
- **Reclassification sélective :** `POST /api/v1/classification/reclassify` ne retraite que les messages non corrigés manuellement (`priority_manual=False` et sans `Feedback`).

---

## 3. Compatibilité Google Apps Script (transitoire)

Le script cloud transitoire `cloud/gmail_sync/Code.gs` utilise uniquement les paramètres du modèle baseline exportés localement et **ne reçoit ni labels privés ni préférences utilisateur**. Cette limite est assumée jusqu'à la migration vers le backend hébergé de la PWA.
