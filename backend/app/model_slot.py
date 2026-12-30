"""Share a single heavy-model slot between local worker processes."""

import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import gettempdir

if os.name == "nt":
    import msvcrt
else:
    import fcntl


@contextmanager
def model_slot():
    path = Path(gettempdir()) / "smartnotify-heavy-model.lock"
    with path.open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
        else:
            yield True
