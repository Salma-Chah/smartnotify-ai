# Guide Utilisateur — SmartNotify AI (PC & iPhone)

## 1. Démarrage rapide en mode démo (Windows, 100 % isolé)
```powershell
# Vérifier toute la suite (Ruff + Pytest + Node)
.\DEV_TEST_WINDOWS.cmd check

# Lancer l'API démo locale (compte demo / smartnotify-demo-local)
.\DEV_TEST_WINDOWS.cmd demo

# Dans un second terminal : lancer le dashboard React/PWA en local
Set-Location frontend
npm run dev
# Ouvrir http://127.0.0.1:5173
```

## 2. Installer la PWA sur iPhone / Android (une fois hébergée en HTTPS)
- **iPhone (Safari, iOS 16.4+) :** ouvrir l'URL HTTPS → icône **Partager** → **Sur l'écran d'accueil** → ouvrir l'icône SmartNotify → autoriser les notifications dans *Paramètres*.
- **Android (Chrome) :** ouvrir l'URL HTTPS → menu **Installer l'application**.
- **Import volontaire iPhone :** voir [ios-shortcuts/README.md](../ios-shortcuts/README.md).

## 3. Utilisation quotidienne
- **Accueil & Inbox :** consulter les compteurs globaux (`P1`, `P2`, `P3`, `À vérifier`), filtrer, rechercher dans les messages déchiffrés et corriger une priorité.
- **Brouillons IA :** lire le message original, modifier le texte, sauvegarder, copier (tous canaux) ou confirmer explicitement l'envoi Gmail (texte exact, destinataire, compte, consentement `gmail.send` distinct). L'IA n'envoie jamais seule.
- **Tâches & Rappels :** confirmer les dates ambiguës, annuler/reporter, exporter en `.ics`.
- **Confidentialité :** régler les durées de rétention, exporter ses données ou lancer une purge confirmée dans *Paramètres*.
