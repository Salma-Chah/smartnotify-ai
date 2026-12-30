"""Create a clean, verified SQLite snapshot for Windows -> hosted migration (never copies secrets/logs)."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import backup_database, database_path


def snapshot(source: Path, target: Path) -> dict:
    backup_database(source, target)
    conn = sqlite3.connect(target)
    try:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchall()
        integrity = conn.execute("PRAGMA integrity_check").fetchall()
        fk = conn.execute("PRAGMA foreign_key_check").fetchall()
        users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        messages = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        reminders = conn.execute("SELECT COUNT(*) FROM reminders").fetchone()[0]
    finally:
        conn.close()
    if integrity != [("ok",)] or fk:
        target.unlink(missing_ok=True)
        raise RuntimeError("Le snapshot a échoué aux contrôles d’intégrité.")
    return {
        "snapshot": str(target),
        "alembic_version": version[0][0] if version else None,
        "integrity": "ok",
        "foreign_keys": "ok",
        "counts": {"users": users, "messages": messages, "reminders": reminders},
        "note": "Clé SMARTNOTIFY_DATA_KEYS NON incluse : transférer séparément par canal sûr.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--source", type=Path, default=None)
    args = parser.parse_args()
    src = args.source.resolve() if args.source else database_path()
    report = snapshot(src, args.destination.resolve())
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
