"""Preflight checker and local secret generator for SmartNotify AI 24/7 VPS deployment."""

from __future__ import annotations

import argparse
import base64
import json
import secrets
import sys
from pathlib import Path

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parents[2]


def generate_secrets() -> dict[str, str]:
    """Generate fresh Fernet key, API key, and VAPID EC P-256 keypair (printed once, never committed)."""
    priv = ec.generate_private_key(ec.SECP256R1())
    priv_pem = priv.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    pub_raw = priv.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    pub_b64 = base64.urlsafe_b64encode(pub_raw).rstrip(b"=").decode("ascii")
    return {
        "SMARTNOTIFY_DATA_KEYS": Fernet.generate_key().decode("ascii"),
        "SMARTNOTIFY_API_KEY": secrets.token_urlsafe(36),
        "SMARTNOTIFY_VAPID_PUBLIC_KEY": pub_b64,
        "SMARTNOTIFY_VAPID_PRIVATE_KEY_PEM": priv_pem.replace("\n", "\\n"),
    }


def run_preflight() -> tuple[bool, list[str]]:
    """Verify deployment files, security guards, Docker binding, PWA assets, and .gitignore."""
    errors: list[str] = []

    required = [
        "Dockerfile.backend",
        "Dockerfile.frontend",
        "docker-compose.yml",
        "deploy/Caddyfile",
        "deploy/Caddyfile.prod.example",
        "backend/.env.production.example",
        "frontend/public/sw.js",
        "frontend/public/manifest.webmanifest",
        "frontend/public/icon-180.png",
        "frontend/public/icon-192.png",
        "frontend/public/icon-512.png",
    ]
    for rel in required:
        if not (ROOT / rel).is_file():
            errors.append(f"Fichier manquant : {rel}")

    docker_backend = (ROOT / "Dockerfile.backend").read_text(encoding="utf-8")
    if "--host" not in docker_backend or "0.0.0.0" not in docker_backend:
        errors.append("Dockerfile.backend doit écouter sur --host 0.0.0.0.")
    if "tesseract-ocr" not in docker_backend:
        errors.append("Dockerfile.backend doit inclure tesseract-ocr pour l'OCR.")

    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    if "condition: service_healthy" not in compose:
        errors.append("docker-compose.yml doit attendre api healthy.")
    if "--all-users" not in compose:
        errors.append("docker-compose.yml doit lancer supervisor.py --all-users.")

    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in (".local/", ".env"):
        if pattern not in gitignore:
            errors.append(f".gitignore doit exclure {pattern}")

    return (len(errors) == 0), errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--generate-secrets",
        action="store_true",
        help="Générer un jeu de secrets frais (Fernet, API key, paire VAPID EC P-256) sur stdout.",
    )
    args = parser.parse_args()

    if args.generate_secrets:
        print(json.dumps(generate_secrets(), indent=2))
        return 0

    ok, errors = run_preflight()
    if not ok:
        for err in errors:
            print(f"[ECHEC] {err}", file=sys.stderr)
        return 1
    print("[OK] Preflight déploiement 24/7 réussi (Docker, Caddy, PWA, .gitignore vérifiés).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
