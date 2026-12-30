"""Local database configuration, encryption and SQLite maintenance."""

import os
import sqlite3
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet, MultiFernet
from sqlalchemy import URL, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = BACKEND_DIR.parent / ".local" / "smartnotify.sqlite3"


def database_path() -> Path:
    return (
        Path(os.getenv("SMARTNOTIFY_DB_PATH") or DEFAULT_DB_PATH).expanduser().resolve()
    )


def sqlite_engine(path: Path) -> Engine:
    engine = create_engine(
        URL.create("sqlite+pysqlite", database=str(path)), hide_parameters=True
    )

    @event.listens_for(engine, "connect")
    def configure_connection(connection, _record):
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA secure_delete = ON")

    return engine


class HistoryDatabase:
    def __init__(self, path: Path, keys: str) -> None:
        self.path = path.resolve()
        try:
            self._cipher = MultiFernet([Fernet(key.strip()) for key in keys.split(",")])
        except ValueError:
            raise ValueError(
                "SMARTNOTIFY_DATA_KEYS doit contenir des clés Fernet valides."
            ) from None
        self.engine = sqlite_engine(self.path)
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)

    @classmethod
    def from_env(cls) -> "HistoryDatabase | None":
        keys = os.getenv("SMARTNOTIFY_DATA_KEYS", "").strip()
        return cls(database_path(), keys) if keys else None

    def encrypt(self, text: str) -> bytes:
        return self.encrypt_bytes(text.encode("utf-8"))

    def decrypt(self, ciphertext: bytes) -> str:
        return self.decrypt_bytes(ciphertext).decode("utf-8")

    def encrypt_bytes(self, content: bytes) -> bytes:
        return self._cipher.encrypt(content)

    def decrypt_bytes(self, ciphertext: bytes) -> bytes:
        return self._cipher.decrypt(ciphertext)

    def rotate(self, ciphertext: bytes) -> bytes:
        return self._cipher.rotate(ciphertext)


def migration_config(engine: Engine | None = None) -> Config:
    config = Config(BACKEND_DIR / "alembic.ini")
    config.set_main_option(
        "script_location", str(BACKEND_DIR / "migrations").replace("%", "%%")
    )
    if engine is not None:
        config.attributes["engine"] = engine
    return config


def upgrade_database(database: HistoryDatabase) -> None:
    database.path.parent.mkdir(parents=True, exist_ok=True)
    with database.engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA journal_mode = WAL").close()
    command.upgrade(migration_config(database.engine), "head")


def backup_database(source: Path, target: Path) -> None:
    source = source.resolve(strict=True)
    target = target.resolve()
    with target.open("xb"):
        pass
    try:
        with (
            closing(
                sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)
            ) as original,
            closing(sqlite3.connect(target)) as backup,
        ):
            original.backup(backup)
            if backup.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise RuntimeError(
                    "La sauvegarde SQLite a échoué au contrôle d’intégrité."
                )
    except BaseException:
        target.unlink(missing_ok=True)
        raise
