"""Application startup and single-instance activation."""

import sys
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QApplication, QMessageBox
from .config import ConfigError
from .ui import MainWindow


def main():
    if "--demo" in sys.argv:
        from .demo import main as demo_main
        return demo_main()
    if "--smoke-test" in sys.argv:
        return smoke_test()
    from PyQt6.QtNetwork import QLocalServer, QLocalSocket
    SERVER_NAME = "DropLinkPublicWorkspaceInstance"

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    
    # Check if another instance is already running
    socket = QLocalSocket()
    socket.connectToServer(SERVER_NAME)
    if socket.waitForConnected(500):
        # Notify the existing instance to show itself
        socket.write(b"show")
        socket.flush()
        socket.disconnectFromServer()
        return 0
        
    # Start the local socket server
    local_server = QLocalServer()
    QLocalServer.removeServer(SERVER_NAME)
    local_server.listen(SERVER_NAME)

    # Применение красивого системного шрифта Segoe UI
    font = QFont("Segoe UI", 10)
    app.setFont(font)
    
    try:
        window = MainWindow(auto_sync_enabled="--no-auto-sync" not in sys.argv)
    except ConfigError as error:
        QMessageBox.critical(None, "Ошибка конфигурации", str(error))
        return 1
    window.show()
    if "--no-auto-sync" in sys.argv:
        window.status_indicator.setText("Автосинхронизация выключена для проверки")
        window.append_log("Запуск с --no-auto-sync: автоматическая синхронизация отключена до перезапуска, настройки проектов не изменены.")
    window.raise_()
    window.activateWindow()

    # Slot to handle activation from a second instance
    def handle_new_connection():
        client_connection = local_server.nextPendingConnection()
        if client_connection:
            if client_connection.waitForReadyRead(500):
                data = client_connection.readAll().data()
                if data == b"show":
                    # Принудительно выводим окно на передний план на Windows, обходя Focus Stealing Prevention
                    window.setWindowFlags(window.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
                    window.showNormal()
                    window.show()
                    window.raise_()
                    window.activateWindow()
                    window.setWindowFlags(window.windowFlags() & ~Qt.WindowType.WindowStaysOnTopHint)
                    window.show()
            client_connection.disconnectFromServer()
            
    local_server.newConnection.connect(handle_new_connection)
    
    return app.exec()


def smoke_test():
    """Launch packaged UI with an empty temporary config and no network access."""
    import os
    import socket
    import tempfile
    from pathlib import Path
    from PyQt6.QtCore import QTimer
    from PyQt6.QtGui import QFontDatabase
    from . import config
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    def blocked(*args, **kwargs):
        raise RuntimeError("Network disabled in smoke test")
    socket.socket.connect = blocked
    socket.socket.connect_ex = blocked
    socket.create_connection = blocked
    with tempfile.TemporaryDirectory(prefix="droplink-smoke-") as directory:
        config.CONFIG_FILE = Path(directory) / "config.json"
        app = QApplication(sys.argv)
        QFontDatabase.addApplicationFont(os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts", "segoeui.ttf"))
        window = MainWindow()
        window.show()
        QTimer.singleShot(500, window.close_app)
        return app.exec()
