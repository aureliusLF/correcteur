"""Tout ce qui dépend du système d'exploitation, derrière une interface commune.

Chaque backend fournit :
- start_hotkey(callback)   écoute globale du double « copier » (callback appelé hors thread GUI)
- read_clipboard()         texte du presse-papiers, ou None pour laisser Qt le lire
- remember_target()        mémorise la fenêtre d'où vient le texte (au déclenchement)
- bring_to_front(window)   met la fenêtre Qt au premier plan malgré l'anti-vol de focus
- restore_target()         rend le focus à la fenêtre d'origine
- paste()                  envoie le raccourci « coller »
- autostart(enable)        lancement automatique à l'ouverture de session
"""

from __future__ import annotations

import sys
from collections.abc import Callable


class Platform:
    name = "générique"
    copy_shortcut = "Ctrl+C ×2"

    def __init__(self, cfg) -> None:
        self.cfg = cfg
        self.detector = None
        self.hotkey_error: str | None = None

    # --- raccourci global -------------------------------------------------
    def start_hotkey(self, callback: Callable[[], None]) -> bool:
        self.hotkey_error = "Raccourci global non pris en charge sur ce système"
        return False

    def set_paused(self, paused: bool) -> None:
        if self.detector:
            self.detector.paused = paused

    # --- presse-papiers / focus / collage --------------------------------
    def read_clipboard(self) -> str | None:
        return None

    def remember_target(self) -> None:
        pass

    def bring_to_front(self, window) -> None:
        window.show()
        window.raise_()
        window.activateWindow()

    def restore_target(self) -> None:
        pass

    @property
    def can_paste(self) -> bool:
        return False

    def paste(self) -> bool:
        return False

    # --- installation -----------------------------------------------------
    def autostart(self, enable: bool = True) -> str:
        return "Démarrage automatique non pris en charge sur ce système"

    def post_install_notes(self) -> list[str]:
        return []


def get_platform(cfg) -> Platform:
    if sys.platform.startswith("linux"):
        from .linux import LinuxPlatform

        return LinuxPlatform(cfg)
    if sys.platform == "win32":
        from .windows import WindowsPlatform

        return WindowsPlatform(cfg)
    if sys.platform == "darwin":
        from .macos import MacPlatform

        return MacPlatform(cfg)
    return Platform(cfg)


def launch_command() -> list[str]:
    """Commande qui relance l'application avec le même interpréteur."""
    exe = sys.executable
    if sys.platform == "win32" and exe.lower().endswith("python.exe"):
        exe = exe[: -len("python.exe")] + "pythonw.exe"  # pas de console
    return [exe, "-m", "correcteur"]
