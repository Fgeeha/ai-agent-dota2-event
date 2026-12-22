"""Starts the local Ollama server on Windows when the Ollama profile needs it."""

import logging
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from .providers import AgentError

logger = logging.getLogger(__name__)

START_TIMEOUT = 30
_NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW, absent from subprocess on other systems


def _address(base_url: str) -> tuple[str, int]:
    try:
        parts = urlsplit(base_url)
        return parts.hostname or "", parts.port or 11434
    except ValueError as e:
        raise AgentError(f"Неверный адрес сервера: {base_url}") from e


def is_running(base_url: str) -> bool:
    host, port = _address(base_url)
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/api/version", timeout=2) as resp:
            return resp.status == 200
    except (OSError, ValueError):
        return False


def find_exe() -> str | None:
    """ollama.exe from the default per-user install folder or from PATH."""
    default = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    if default.is_absolute() and default.is_file():
        return str(default)
    # On Windows which() looks in the current folder first. That may be Downloads, so anything
    # found there is not trusted; the folders of PATH are searched one by one instead.
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        exe = Path(folder.strip('"')) / "ollama.exe"
        if exe.is_absolute() and exe.is_file():
            return str(exe)
    return None


class Server:
    """An `ollama serve` owned by this app; one started by anyone else is left alone."""

    def __init__(self) -> None:
        self._process: subprocess.Popen | None = None
        self._port = 0  # the port our own server listens on
        self._lock = threading.Lock()  # startup and a scan may ask at the same time

    def ensure(self, base_url: str) -> bool:
        """Make sure the server answers (call from a worker thread).

        Returns True if it had to be started. Remote servers and other systems are not touched:
        there a missing server is reported by the request itself.
        """
        host, port = _address(base_url)
        if sys.platform != "win32" or host not in ("127.0.0.1", "localhost"):
            return False
        with self._lock:
            if is_running(base_url):
                return False
            exe = find_exe()
            if exe is None:
                raise AgentError("Ollama не установлена. Установите её с ollama.com или "
                                 "командой: winget install Ollama.Ollama")
            if self._port != port:
                self.stop()  # the address was changed: ours still listens on the old port
            process = self._process
            if process is None or process.poll() is not None:
                logger.info("Starting %s serve on port %d", exe, port)
                try:
                    process = subprocess.Popen(
                        [exe, "serve"], env={**os.environ, "OLLAMA_HOST": f"127.0.0.1:{port}"},
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
                except OSError as e:
                    raise AgentError(f"Не удалось запустить Ollama: {e}") from e
                self._process, self._port = process, port
            deadline = time.monotonic() + START_TIMEOUT
            while time.monotonic() < deadline:
                if is_running(base_url):
                    return True
                if process.poll() is not None:
                    raise AgentError("Ollama сразу закрылась (код "
                                     f"{process.returncode}). Попробуйте: ollama serve")
                time.sleep(0.3)
            raise AgentError(f"Ollama не ответила за {START_TIMEOUT} с.")

    def stop(self) -> None:
        """Stop only our own server, with the model runners it has spawned."""
        process, self._process = self._process, None
        if process is None or process.poll() is not None:
            return
        taskkill = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "taskkill.exe"
        subprocess.run([str(taskkill), "/PID", str(process.pid), "/T", "/F"], check=False,
                       capture_output=True, creationflags=_NO_WINDOW)
