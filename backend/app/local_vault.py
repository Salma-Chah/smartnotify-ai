"""Open the persistent history, using Windows DPAPI for the default local key."""

import ctypes
import os
import sys
from ctypes import wintypes
from pathlib import Path
from tempfile import NamedTemporaryFile

from cryptography.fernet import Fernet

from app.db import HistoryDatabase, database_path


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def dpapi(data: bytes, *, decrypt: bool = False) -> bytes:
    if sys.platform != "win32":
        raise OSError("Le coffre DPAPI est disponible sous Windows.")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    operation = crypt32.CryptUnprotectData if decrypt else crypt32.CryptProtectData
    operation.argtypes = [
        ctypes.POINTER(DataBlob),
        ctypes.c_void_p,
        ctypes.POINTER(DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(DataBlob),
    ]
    operation.restype = wintypes.BOOL
    raw = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source = DataBlob(len(raw), raw)
    output = DataBlob()
    no_ui = 1
    if not operation(
        ctypes.byref(source), None, None, None, None, no_ui, ctypes.byref(output)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(output.data, output.size)
    finally:
        kernel32.LocalFree(output.data)


def initialize_key(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encrypted = dpapi(Fernet.generate_key())
    temporary_path = None
    try:
        with NamedTemporaryFile(
            dir=path.parent, prefix="key-", delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(encrypted)
            temporary.flush()
            os.fsync(temporary.fileno())
        # Sur Windows, rename échoue si un autre processus a déjà publié sa clé.
        temporary_path.rename(path)
    except FileExistsError:
        pass
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def open_history(*, initialize: bool = False) -> HistoryDatabase | None:
    configured = HistoryDatabase.from_env()
    if configured is not None:
        return configured

    if os.getenv("SMARTNOTIFY_DB_PATH") or sys.platform != "win32":
        if initialize:
            raise ValueError(
                "Configure SMARTNOTIFY_DATA_KEYS pour activer cet historique."
            )
        return None

    data_path = database_path()
    profile = os.getenv("LOCALAPPDATA")
    if not profile:
        raise ValueError("Le profil Windows local est indisponible.")
    key_path = Path(profile) / "SmartNotifyAI" / "history-key.dpapi"
    if not key_path.is_file():
        if not initialize:
            return None
        if data_path.exists():
            raise ValueError(
                "La base existe déjà. Rétablis sa clé de chiffrement avant de l’ouvrir."
            )
        initialize_key(key_path)
    return HistoryDatabase(
        data_path, dpapi(key_path.read_bytes(), decrypt=True).decode("ascii")
    )
