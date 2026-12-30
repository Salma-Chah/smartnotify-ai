# Architecture Finale — SmartNotify AI V1

## 1. Vue d'ensemble (PWA + FastAPI + Workers + Stockage chiffré)

```mermaid
flowchart LR
    U["Utilisateur (iPhone / Android / PC)"] --> P["Proxy HTTPS même origine (Caddy)"]
    P --> FE["Frontend React + TS + Vite (PWA)"]
    P --> API["API FastAPI (/api/v1)"]
    G["Gmail API (OAuth)"] --> API
    T["Bot Telegram dédié"] --> API
    W["Meta WhatsApp Business (Webhook signé)"] --> P
    LN["LinkedIn via Gmail (DKIM/DMARC)"] --> G
    API --> DB[("SQLite chiffré Fernet (Alembic 0001-0009)")]
    DB --> SUP["Supervisor Worker (1 job IA lourd à la fois)"]
    SUP --> EXT["Extraction PDF/Image/Audio"]
    SUP --> CLS["Classification TF-IDF + LogReg + Règles VIP"]
    SUP --> LLM["Ollama Qwen2.5 1.5B (loopback, brouillons uniquement)"]
    SUP --> PUSH["Rappels & Web Push Outbox"]
```

## 2. Garde-fou humain d'envoi (Human-in-the-Loop)

```mermaid
sequenceDiagram
    participant U as Utilisateur
    participant API as Backend FastAPI
    participant LLM as Ollama Qwen (local)
    participant GM as Gmail API
    API->>LLM: Contexte borné (données non fiables)
    LLM-->>API: Brouillon JSON (jamais d'outil d'envoi)
    U->>API: PATCH /drafts/{id} (édition + version)
    U->>API: POST /drafts/{id}/approve (fige version exacte)
    U->>API: POST /drafts/{id}/send (destinataire + compte + clé idempotente)
    API->>GM: Envoi uniquement avec scope gmail.send séparé
    GM-->>API: sent / unknown (jamais de retry aveugle)
```

## 3. Périmètre et limites explicites
- **Sources :** Gmail, Telegram (bot privé associé), WhatsApp Business (Cloud API officielle), LinkedIn (notifications Gmail authentifiées), import volontaire (`/api/v1/ingest/share`). Instagram exclu.
- **Limites iOS & LinkedIn :** aucune interception des notifications privées iOS, aucun WhatsApp personnel/Web, aucun DM LinkedIn inventé si absent de l'email.
- **Un seul livreur de rappels :** `delivery_authority` (`local` / `handover_to_cloud` / `cloud` / `handover_to_local` / `suspended`) empêche tout double envoi.
