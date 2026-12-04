"""Windows : crochet clavier bas niveau (pynput), SendInput pour coller, clé Run pour l'autostart.

Aucun droit administrateur nécessaire.
"""

from __future__ import annotations

import ctypes
import logging
import subprocess
import time

from ..hotkey import CTRL, DoubleCopyDetector
from . import Platform, launch_command

log = logging.getLogger(__name__)

VK_C = 0x43
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _token(key) -> str:
    from pynput.keyboard import Key, KeyCode

    mapping = {
        Key.ctrl: "ctrl_l",
        Key.ctrl_l: "ctrl_l",
        Key.ctrl_r: "ctrl_r",
        Key.alt: "alt_l",
        Key.alt_l: "alt_l",
        Key.alt_r: "alt_r",
        Key.alt_gr: "alt_r",
        Key.cmd: "cmd_l",
        Key.cmd_l: "cmd_l",
        Key.cmd_r: "cmd_r",
        Key.shift: "shift_l",
        Key.shift_l: "shift_l",
        Key.shift_r: "shift_r",
    }
    if key in mapping:
        return mapping[key]
    if isinstance(key, KeyCode):
        # Avec Ctrl enfoncé, key.char vaut "\x03" : on se fie au code virtuel (indépendant
        # de la disposition AZERTY/QWERTY pour la lettre C).
        if key.vk == VK_C or key.char in ("c", "C", "\x03"):
            return "c"
        return f"other:{key.vk or key.char}"
    return f"other:{key}"


class WindowsPlatform(Platform):
    name = "Windows"

    def __init__(self, cfg) -> None:
        super().__init__(cfg)
        from ctypes import wintypes as w

        self._target_hwnd = None
        u = self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        # Types explicites : sans eux, les HWND 64 bits seraient tronqués en int 32 bits
        u.GetForegroundWindow.restype = w.HWND
        u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        u.GetWindowThreadProcessId.restype = w.DWORD
        u.AttachThreadInput.argtypes = [w.DWORD, w.DWORD, w.BOOL]
        for fn in ("SetForegroundWindow", "BringWindowToTop", "SetFocus"):
            getattr(u, fn).argtypes = [w.HWND]
        u.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
        self._kernel32.GetCurrentThreadId.restype = w.DWORD

    def start_hotkey(self, callback) -> bool:
        try:
            from pynput import keyboard
        except ImportError as exc:
            self.hotkey_error = f"pynput manquant : {exc}"
            return False
        self.detector = det = DoubleCopyDetector(self.cfg.double_press_window_s, primary=CTRL)

        def on_press(key):
            if det.feed(_token(key), True, time.monotonic()):
                callback()

        def on_release(key):
            det.feed(_token(key), False, time.monotonic())

        self._listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        self._listener.daemon = True
        self._listener.start()
        return True

    # --- focus -----------------------------------------------------------
    def remember_target(self) -> None:
        self._target_hwnd = self._user32.GetForegroundWindow()

    def bring_to_front(self, window) -> None:
        """Windows refuse SetForegroundWindow à un processus en arrière-plan.
        Contournement documenté : s'attacher le temps d'un instant à la file d'entrée
        du thread qui a le focus."""
        window.show()
        window.raise_()
        hwnd = int(window.winId())
        u, k = self._user32, self._kernel32
        fg = u.GetForegroundWindow()
        fg_tid = u.GetWindowThreadProcessId(fg, None)
        my_tid = k.GetCurrentThreadId()
        attached = fg_tid != my_tid and u.AttachThreadInput(my_tid, fg_tid, True)
        try:
            u.ShowWindow(hwnd, 5)  # SW_SHOW
            u.BringWindowToTop(hwnd)
            u.SetForegroundWindow(hwnd)
            u.SetFocus(hwnd)
        finally:
            if attached:
                u.AttachThreadInput(my_tid, fg_tid, False)
        window.activateWindow()

    def restore_target(self) -> None:
        if self._target_hwnd:
            self._user32.SetForegroundWindow(self._target_hwnd)

    # --- collage ---------------------------------------------------------
    @property
    def can_paste(self) -> bool:
        return True

    def paste(self) -> bool:
        from pynput.keyboard import Controller, Key

        kb = Controller()
        with kb.pressed(Key.ctrl):
            kb.press("v")
            kb.release("v")
        return True

    # --- installation ----------------------------------------------------
    def autostart(self, enable: bool = True) -> str:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enable:
                cmd = subprocess.list2cmdline(launch_command())
                winreg.SetValueEx(key, "Correcteur", 0, winreg.REG_SZ, cmd)
                return "Démarrage automatique activé (clé Run de l'utilisateur)"
            try:
                winreg.DeleteValue(key, "Correcteur")
            except FileNotFoundError:
                pass
            return "Démarrage automatique désactivé"

    def post_install_notes(self) -> list[str]:
        return [
            "Dans un terminal Windows, « Remplacer » envoie Ctrl+V : il colle bien dans "
            "Windows Terminal, mais pas dans l'ancienne console cmd.exe.",
        ]
