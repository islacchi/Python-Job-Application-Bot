"""Single-instance guard using a local socket.

Prevents two windows from writing the same SQLite databases at once and lets a
second launch raise the existing window.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

DEFAULT_KEY = "JobApplyBot"
CONNECT_TIMEOUT_MS = 300


class SingleInstance(QObject):
    activated = Signal()

    def __init__(self, key: str = DEFAULT_KEY, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.key = key
        self._server: QLocalServer | None = None

    def try_acquire(self) -> bool:
        """Return True when this process is the first instance."""
        probe = QLocalSocket()
        probe.connectToServer(self.key)
        if probe.waitForConnected(CONNECT_TIMEOUT_MS):
            probe.write(b"activate")
            probe.waitForBytesWritten(CONNECT_TIMEOUT_MS)
            probe.disconnectFromServer()
            return False

        # A crashed instance can leave a stale endpoint behind.
        QLocalServer.removeServer(self.key)
        server = QLocalServer(self)
        if not server.listen(self.key):
            # Never block startup just because the guard could not listen.
            return True
        server.newConnection.connect(self._on_new_connection)
        self._server = server
        return True

    def _on_new_connection(self) -> None:
        if self._server is None:
            return
        socket = self._server.nextPendingConnection()
        if socket is not None:
            socket.readAll()
            socket.disconnectFromServer()
            socket.deleteLater()
        self.activated.emit()

    def close(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
