# Extraction multimodale sécurisée (PDF, Images/OCR, Audio, Texte)

## 1. Pipeline et provenance

Flux complet : **`POST /api/v1/ingest/share` (ou connecteur autorisé) → validation sécurité → chiffrement au repos → job `extract_media` → `AttachmentExtraction` → `classify_message`**.

- **Préservation de l'original :** le texte extrait d'un PDF, d'une image ou d'un audio est stocké séparément et chiffré dans `attachment_extractions` (`extracted_ciphertext`) ; il n'écrase jamais le message original (`messages.content_ciphertext`).
- **Provenance & états :** chaque résultat indique `modality` (`pdf`/`image`/`audio`/`text`), `state` (`pending`/`processing`/`extracted`/`partial`/`missing`/`failed`/`unsupported`), `provenance` (numéro de page ou timestamps audio), `confidence`, `error_code`, `extractor_version` et `warnings`.
- **Reprocessing idempotent :** clé unique `(user_id, attachment_id, content_sha256, extractor_version)`.
- **Suppression en cascade :** `ON DELETE CASCADE` depuis `users`, `messages` et `attachments`.

## 2. Moteurs locaux (CPU, 8 Go RAM, zéro cloud par défaut)

| Modalité | Moteur | État sur ce poste Windows | Limites & sécurité |
|---|---|---|---|
| **PDF natif** | `pypdf` (BSD) | **Installé (`6.21.4`) et vérifié en réel** | Max 10 Mio, max 25 pages, rejet PDF chiffrés par mot de passe (`unsupported`) et PDF corrompus (`failed`) |
| **Images / PDF scanné** | `Pillow` (MIT-CMU) + **Tesseract OCR** (CLI local optionnel) | `Pillow 12.3.0` installé ; **binaire `tesseract` absent** → état honnête `unsupported` (`ocr_binary_unavailable`), jamais de faux texte | EXIF transpose, max `6000x6000` / 25 Mpx (anti decompression bomb), timeout 15 s, max 5 pages OCR sur PDF scanné |
| **Audio** | Réutilisation unique de `faster-whisper` CPU INT8 + `audio_validation.py` + `model_slot()` | **Installé (`1.2.1` + `av 18.1.1`)** | Max 10 Mio, max 180 s, 1 job lourd à la fois (`429`/retry si occupé) ; ne retranscrit jamais un vocal Telegram déjà transcrit |

### Prérequis optionnel pour activer l'OCR réel sous Windows
1. Installer Tesseract OCR (`winget install UB-Mannheim.TesseractOCR` ou installeur officiel) avec les packs de langues **`fra`**, **`eng`** et **`ara`**.
2. Vérifier que `tesseract --version` est dans le `PATH`. SmartNotify détecte automatiquement le binaire au lancement suivant.

## 3. Contrôles de sécurité
- Validation par **magic bytes + extension + MIME** (refus des fichiers incohérents, exécutables `MZ`/`ELF`, archives `ZIP`/`RAR`/`7z`/`GZIP`, scripts `.html`/`.js`/`.ps1`/`.svg`).
- Fichiers temporaires aléatoires systématiquement supprimés (`finally`), jamais de nom de fichier client utilisé comme chemin disque.
- Aucune macro, aucun script ni aucune instruction contenue dans un document (prompt injection) n'est exécuté ni connecté à une route d'envoi.
