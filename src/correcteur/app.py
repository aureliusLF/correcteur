"""Application résidente : écoute le double « copier » et ouvre la fenêtre de correction.

correcteur              démarre le service (en arrière-plan, icône dans la barre système)
correcteur --ouvrir     corrige le presse-papiers (démarre le service s'il ne tourne pas)
correcteur --quitter    arrête le service
"""

from __future__ import annotations

import getpass
import logging
import signal
import sys
import threading

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from .config import Config
from .languagetool import LanguageTool
from .plateformes import get_platform
from .window import CorrectorWindow

log = logging.getLogger("correcteur")
APP_ID = "io.github.correcteur.Correcteur"
SOCKET_NAME = f"correcteur-{getpass.getuser()}"


def _send_to_running(command: str) -> bool:
    """Transmet une commande à l'instance déjà lancée. False s'il n'y en a pas."""
    sock = QLocalSocket()
    sock.connectToServer(SOCKET_NAME)
    if not sock.waitForConnected(300):
        return False
    sock.write(command.encode())
    sock.flush()
    sock.waitForBytesWritten(500)
    sock.disconnectFromServer()
    return True


def _make_icon() -> QIcon:
    pix = QPixmap(64, 64)
    pix.fill(QColor(0, 0, 0, 0))
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#3584e4"))
    p.setPen(QColor(0, 0, 0, 0))
    p.drawEllipse(2, 2, 60, 60)
    p.setPen(QColor("white"))
    f = QFont()
    f.setBold(True)
    f.setPixelSize(40)
    p.setFont(f)
    p.drawText(pix.rect(), 0x84, "✓")  # AlignCenter
    p.end()
    return QIcon(pix)


class _Trigger(QObject):
    fired = Signal()  # émis depuis le thread clavier, reçu dans le thread Qt


class Correcteur:
    def __init__(self, qapp: QApplication):
        self.qapp = qapp
        self.cfg = Config.load()
        self.platform = get_platform(self.cfg)
        self.lt = LanguageTool(self.cfg)
        self.lt_ready = threading.Event()
        self.window = CorrectorWindow(self.cfg, self.lt, self.lt_ready, self.platform.can_paste)
        self.window.finished.connect(self._on_finished)
        self.window.setWindowIcon(_make_icon())

        self.server = QLocalServer()
        QLocalServer.removeServer(SOCKET_NAME)  # socket orphelin d'un plantage
        self.server.listen(SOCKET_NAME)
        self.server.newConnection.connect(self._on_connection)

        threading.Thread(target=self._start_languagetool, daemon=True).start()
        # Les déclenchements arrivent d'un thread clavier : on repasse par la boucle Qt
        self._trigger = _Trigger()
        # Laisser l'application source finir de remplir le presse-papiers
        self._trigger.fired.connect(lambda: QTimer.singleShot(150, self.open_correction))

        if self.platform.start_hotkey(self._on_hotkey):
            log.info("Prêt : %s sur un texte sélectionné", self.platform.copy_shortcut)
        else:
            log.error("Raccourci global inactif : %s", self.platform.hotkey_error)
        self._setup_tray()

    # --------------------------------------------------------------
    def _setup_tray(self) -> None:
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(_make_icon())
        self.tray.setToolTip(f"Correcteur — {self.platform.copy_shortcut}")
        menu = QMenu()
        menu.addAction("Corriger le presse-papiers", self.open_correction)
        self.pause_action = menu.addAction("Mettre en pause", self._toggle_pause)
        menu.addSeparator()
        menu.addAction("Quitter", self.qapp.quit)
        self.tray.setContextMenu(menu)
        self._menu = menu
        self.tray.activated.connect(
            lambda reason: (
                self.open_correction()
                if reason == QSystemTrayIcon.ActivationReason.Trigger
                else None
            )
        )
        self.tray.show()
        if self.platform.hotkey_error:
            self.tray.showMessage("Correcteur", self.platform.hotkey_error)

    def _toggle_pause(self) -> None:
        paused = not (self.platform.detector and self.platform.detector.paused)
        self.platform.set_paused(paused)
        self.pause_action.setText("Reprendre" if paused else "Mettre en pause")

    def _start_languagetool(self) -> None:
        try:
            self.lt.start()
            if self.lt.wait_ready(120):
                self.lt.check("Ceci est une phrase de test.", "fr")  # chauffe
                self.lt_ready.set()
                log.info("LanguageTool prêt")
            else:
                log.error("LanguageTool ne répond pas après 120 s")
        except Exception:
            log.exception("Impossible de démarrer LanguageTool")

    def _on_connection(self) -> None:
        sock = self.server.nextPendingConnection()
        if sock.waitForReadyRead(500):
            cmd = bytes(sock.readAll()).decode(errors="replace").strip()
            if cmd == "ouvrir":
                self.open_correction()
            elif cmd == "quitter":
                self.qapp.quit()
        sock.disconnectFromServer()

    # --------------------------------------------------------------
    def _on_hotkey(self) -> None:  # thread clavier : seulement un signal Qt
        self.platform.remember_target()
        self._trigger.fired.emit()

    def open_correction(self) -> None:
        text = self.platform.read_clipboard()
        if text is None:
            text = QApplication.clipboard().text()
        self.window.open_with(text)
        self.platform.bring_to_front(self.window)

    def _on_finished(self, text: str, paste: bool) -> None:
        QApplication.clipboard().setText(text)
        self.window.hide()
        if paste:
            # Laisser le système rendre le focus à la fenêtre d'origine avant de coller
            QTimer.singleShot(250, self.platform.restore_target)
            QTimer.singleShot(450, self.platform.paste)

    def shutdown(self) -> None:
        self.lt.stop()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    args = argv[1:]
    if "--installer" in args:
        from .installer import main as install

        return install([a for a in args if a != "--installer"])

    QApplication.setApplicationName("correcteur")
    QApplication.setApplicationDisplayName("Correcteur")
    QApplication.setDesktopFileName(APP_ID)  # app_id Wayland (extension GNOME de focus)
    qapp = QApplication(argv[:1])
    qapp.setQuitOnLastWindowClosed(False)

    command = (
        "quitter" if "--quitter" in args else "ouvrir" if {"--ouvrir", "-o"} & set(args) else ""
    )
    if _send_to_running(command or "ping"):
        if not command:
            log.info("Le correcteur tourne déjà.")
        return 0
    if command == "quitter":
        log.info("Le correcteur ne tournait pas.")
        return 0

    signal.signal(signal.SIGINT, signal.SIG_DFL)  # Ctrl+C dans le terminal = quitter
    app = Correcteur(qapp)
    qapp.aboutToQuit.connect(app.shutdown)
    if command == "ouvrir":
        QTimer.singleShot(0, app.open_correction)
    return qapp.exec()
