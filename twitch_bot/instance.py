"""OS-backed per-channel lock. Released on normal exit and process termination."""
import hashlib
import os
from pathlib import Path
import tempfile


class InstanceLock:
    def __init__(self, channel, directory=None):
        key = hashlib.sha256(channel.casefold().encode()).hexdigest()[:24]
        self.path = Path(directory or tempfile.gettempdir()) / f"twitch-chat-{key}.lock"
        self.file = None

    def __enter__(self):
        handle = self.path.open("a+b")
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0, 2)
                if handle.tell() == 0:
                    handle.write(b"0")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            raise ValueError("Бот для этого канала уже запущен на этом компьютере. Остановите предыдущий процесс.") from None
        self.file = handle
        return self

    def __exit__(self, *args):
        # Closing the handle releases the OS lock. Do not unlink: that creates an inode race.
        self.file.close()
        self.file = None
