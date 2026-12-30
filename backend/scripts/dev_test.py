"""Lanceur unique dev/test isolé pour SmartNotify AI (sans comptes réels)."""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
PYTHON = BACKEND_DIR / ".venv" / "Scripts" / "python.exe"
RUFF = BACKEND_DIR / ".venv" / "Scripts" / "ruff.exe"
MANAGE_DATA = BACKEND_DIR / "scripts" / "manage_data.py"
SERVE_LOCAL = BACKEND_DIR / "scripts" / "serve_local.py"
NODE_TEST = REPO_ROOT / "cloud" / "gmail_reminders" / "Code.test.cjs"


def _python_exe() -> str:
    return str(PYTHON) if PYTHON.exists() else sys.executable


def run_checks() -> int:
    py = _python_exe()
    steps: list[tuple[str, list[str], Path]] = []
    if RUFF.exists():
        steps.append(
            (
                "Ruff (backend)",
                [str(RUFF), "check", "app", "migrations", "scripts", "tests"],
                BACKEND_DIR,
            )
        )
    steps.append(
        ("Pytest (backend)", [py, "-m", "pytest", "-q", "tests"], BACKEND_DIR)
    )
    node = shutil.which("node")
    if node and NODE_TEST.exists():
        steps.append(
            ("Node test (cloud/gmail_reminders)", [node, "--test", str(NODE_TEST)], REPO_ROOT)
        )

    for label, cmd, cwd in steps:
        print(f"\n=== {label} ===", flush=True)
        result = subprocess.run(cmd, cwd=cwd, check=False)
        if result.returncode != 0:
            print(f"[ECHEC] {label} (code {result.returncode})", file=sys.stderr)
            return result.returncode
    print("\n[OK] Toutes les vérifications dev/test ont réussi.")
    return 0


def run_demo(port: int) -> int:
    py = _python_exe()
    print(
        f"Démarrage de l'API en mode démo isolé sur http://127.0.0.1:{port} "
        "(aucun compte réel ni worker externe démarré).",
        flush=True,
    )
    return subprocess.run(
        [py, "-X", "utf8", str(SERVE_LOCAL), "--demo", "--port", str(port)],
        cwd=REPO_ROOT,
        check=False,
    ).returncode


def run_backup_test(output: Path | None) -> int:
    """Crée une base fictive migrée (0001->head), la sauvegarde et vérifie la restauration."""
    sys.path.insert(0, str(BACKEND_DIR))
    from sqlalchemy import select

    from app.db import HistoryDatabase, upgrade_database
    from app.demo_data import DEMO_USERNAME, seed_demo
    from app.models import Message, User

    py = _python_exe()
    key = Fernet.generate_key().decode("ascii")

    with tempfile.TemporaryDirectory(prefix="smartnotify-backup-test-") as tmp:
        tmp_path = Path(tmp)
        source_db = tmp_path / "source_demo.sqlite3"
        backup_db = output.resolve() if output else (tmp_path / "backup_demo.sqlite3")

        db = HistoryDatabase(source_db, key)
        try:
            upgrade_database(db)
            seed_demo(db)
        finally:
            db.engine.dispose()

        env = os.environ.copy()
        env["SMARTNOTIFY_DB_PATH"] = str(source_db)
        env["SMARTNOTIFY_DATA_KEYS"] = key

        res = subprocess.run(
            [py, "-X", "utf8", str(MANAGE_DATA), "backup", str(backup_db)],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            print(res.stderr or res.stdout, file=sys.stderr)
            return res.returncode

        conn = sqlite3.connect(backup_db)
        try:
            version = conn.execute("SELECT version_num FROM alembic_version").fetchall()
            integrity = conn.execute("PRAGMA integrity_check").fetchall()
            fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
        finally:
            conn.close()

        restored = HistoryDatabase(backup_db, key)
        try:
            with restored.sessions() as session:
                user = session.scalar(select(User).where(User.username == DEMO_USERNAME))
                msg_count = len(session.scalars(select(Message)).all())
        finally:
            restored.engine.dispose()

        if version != [("0011",)] or integrity != [("ok",)] or fk_errors or user is None or msg_count < 1:
            print(
                f"[ECHEC] Vérification restauration invalide: version={version}, "
                f"integrity={integrity}, fk={fk_errors}, user={bool(user)}, messages={msg_count}",
                file=sys.stderr,
            )
            return 1

        print(
            f"[OK] Sauvegarde/restauration de test vérifiée : version={version[0][0]}, "
            f"integrity=ok, foreign_keys=ok, utilisateur={DEMO_USERNAME}, messages={msg_count}."
        )
        if output:
            print(f"Copie de test fictive conservée : {backup_db}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Lanceur dev/test isolé SmartNotify AI (ne démarre aucun worker de compte réel)."
    )
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("check", help="Exécuter Ruff, Pytest backend et tests Node (défaut).")
    demo = sub.add_parser("demo", help="Lancer l'API démo isolée sur 127.0.0.1.")
    demo.add_argument("--port", type=int, default=8000)
    bkp = sub.add_parser(
        "backup-test",
        help="Tester migrations + sauvegarde + restauration sur une base fictive isolée.",
    )
    bkp.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Chemin facultatif où conserver la sauvegarde fictive (ne doit pas exister).",
    )
    args = parser.parse_args()
    cmd = args.command or "check"
    if cmd == "check":
        return run_checks()
    if cmd == "demo":
        return run_demo(args.port)
    if cmd == "backup-test":
        return run_backup_test(args.output)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
