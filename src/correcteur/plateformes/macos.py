"""macOS : Cmd+C ×2 via un event tap Quartz (écoute seule), Cmd+V simulé, LaunchAgent.

Autorisations demandées au premier lancement (Réglages Système › Confidentialité et sécurité) :
- « Surveillance de l'entrée » : pour détecter Cmd+C ×2
- « Accessibilité » : pour coller automatiquement (Cmd+V)
Elles sont accordées à l'exécutable Python (ou à l'app empaquetée) qui lance le correcteur.

On utilise directement Quartz plutôt que pynput : pynput appelle des API de saisie
(TSM) hors du thread principal, ce qui fait planter les macOS récents.
"""

from __future__ import annotations

import logging
import plistlib
import subprocess
import threading
import time
from pathlib import Path

from ..hotkey import CMD, DoubleCopyDetector
from . import Platform, launch_command

log = logging.getLogger(__name__)

KVK_ANSI_C = 8  # position physique de C (identique en QWERTY et AZERTY Mac)
KVK_ANSI_V = 9
LABEL = "io.github.correcteur"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


class MacPlatform(Platform):
    name = "macOS"
    copy_shortcut = "⌘C ×2"

    def __init__(self, cfg) -> None:
        super().__init__(cfg)
        self._target_app = None
        self._make_accessory()

    @staticmethod
    def _make_accessory() -> None:
        """Pas d'icône dans le Dock : app de barre des menus (et activation autorisée)."""
        try:
            from AppKit import NSApplication

            NSApplication.sharedApplication().setActivationPolicy_(1)  # Accessory
        except Exception as exc:  # noqa: BLE001
            log.warning("Impossible de passer en app de barre des menus : %s", exc)

    # --- raccourci global -------------------------------------------------
    def start_hotkey(self, callback) -> bool:
        import Quartz as Q

        if hasattr(Q, "CGPreflightListenEventAccess") and not Q.CGPreflightListenEventAccess():
            Q.CGRequestListenEventAccess()  # affiche la demande d'autorisation
            self.hotkey_error = (
                "Autorise « Surveillance de l'entrée » pour Python dans Réglages Système › "
                "Confidentialité et sécurité, puis relance le correcteur."
            )
            return False
        self.detector = det = DoubleCopyDetector(self.cfg.double_press_window_s, primary=CMD)
        flag_keys = {
            "cmd_l": Q.kCGEventFlagMaskCommand,
            "ctrl_l": Q.kCGEventFlagMaskControl,
            "alt_l": Q.kCGEventFlagMaskAlternate,
            "shift_l": Q.kCGEventFlagMaskShift,
        }
        state = {"tap": None}

        def handler(_proxy, etype, event, _refcon):
            if etype in (Q.kCGEventTapDisabledByTimeout, Q.kCGEventTapDisabledByUserInput):
                Q.CGEventTapEnable(state["tap"], True)  # macOS désactive les taps trop lents
                return event
            now = time.monotonic()
            if etype == Q.kCGEventFlagsChanged:
                flags = Q.CGEventGetFlags(event)
                for tok, mask in flag_keys.items():
                    down = bool(flags & mask)
                    if down != (tok in det.down):
                        det.feed(tok, down, now)
                return event
            code = Q.CGEventGetIntegerValueField(event, Q.kCGKeyboardEventKeycode)
            tok = "c" if code == KVK_ANSI_C else f"other:{code}"
            if etype == Q.kCGEventKeyDown:
                rep = bool(Q.CGEventGetIntegerValueField(event, Q.kCGKeyboardEventAutorepeat))
                if det.feed(tok, True, now, repeat=rep):
                    callback()
            elif etype == Q.kCGEventKeyUp:
                det.feed(tok, False, now)
            return event

        mask = (
            Q.CGEventMaskBit(Q.kCGEventKeyDown)
            | Q.CGEventMaskBit(Q.kCGEventKeyUp)
            | Q.CGEventMaskBit(Q.kCGEventFlagsChanged)
        )
        ready = threading.Event()

        def run():
            tap = Q.CGEventTapCreate(
                Q.kCGSessionEventTap,
                Q.kCGHeadInsertEventTap,
                Q.kCGEventTapOptionListenOnly,
                mask,
                handler,
                None,
            )
            state["tap"] = tap
            ready.set()
            if tap is None:
                return
            src = Q.CFMachPortCreateRunLoopSource(None, tap, 0)
            Q.CFRunLoopAddSource(Q.CFRunLoopGetCurrent(), src, Q.kCFRunLoopCommonModes)
            Q.CGEventTapEnable(tap, True)
            Q.CFRunLoopRun()

        threading.Thread(target=run, daemon=True, name="hotkey-quartz").start()
        ready.wait(5)
        if state["tap"] is None:
            self.hotkey_error = (
                "Event tap refusé : vérifie l'autorisation « Surveillance de l'entrée »."
            )
            return False
        return True

    # --- focus -----------------------------------------------------------
    def remember_target(self) -> None:
        try:
            from AppKit import NSWorkspace

            self._target_app = NSWorkspace.sharedWorkspace().frontmostApplication()
        except Exception:  # noqa: BLE001
            self._target_app = None

    def bring_to_front(self, window) -> None:
        from AppKit import NSApplication

        window.show()
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        window.raise_()
        window.activateWindow()

    def restore_target(self) -> None:
        if self._target_app is not None:
            self._target_app.activateWithOptions_(1 << 1)  # IgnoringOtherApps

    # --- collage ---------------------------------------------------------
    @property
    def can_paste(self) -> bool:
        import Quartz as Q

        if hasattr(Q, "CGPreflightPostEventAccess"):
            return bool(Q.CGPreflightPostEventAccess())
        return True

    def paste(self) -> bool:
        import Quartz as Q

        if hasattr(Q, "CGPreflightPostEventAccess") and not Q.CGPreflightPostEventAccess():
            Q.CGRequestPostEventAccess()
            return False
        for down in (True, False):
            ev = Q.CGEventCreateKeyboardEvent(None, KVK_ANSI_V, down)
            Q.CGEventSetFlags(ev, Q.kCGEventFlagMaskCommand)
            Q.CGEventPost(Q.kCGHIDEventTap, ev)
            time.sleep(0.02)
        return True

    # --- installation ----------------------------------------------------
    def autostart(self, enable: bool = True) -> str:
        uid = subprocess.run(["id", "-u"], capture_output=True, text=True).stdout.strip()
        domain = f"gui/{uid}"
        subprocess.run(["launchctl", "bootout", domain, str(PLIST)], capture_output=True)
        if not enable:
            PLIST.unlink(missing_ok=True)
            return "Démarrage automatique désactivé"
        PLIST.parent.mkdir(parents=True, exist_ok=True)
        logs = Path.home() / "Library" / "Logs" / "correcteur.log"
        with PLIST.open("wb") as fh:
            plistlib.dump(
                {
                    "Label": LABEL,
                    "ProgramArguments": launch_command(),
                    "RunAtLoad": True,
                    "KeepAlive": {"SuccessfulExit": False},
                    "ProcessType": "Interactive",
                    "StandardOutPath": str(logs),
                    "StandardErrorPath": str(logs),
                },
                fh,
            )
        subprocess.run(["launchctl", "bootstrap", domain, str(PLIST)], capture_output=True)
        return f"LaunchAgent installé ({PLIST}) · journaux : {logs}"

    def post_install_notes(self) -> list[str]:
        return [
            "Au premier lancement, macOS demande deux autorisations pour Python : "
            "« Surveillance de l'entrée » (Cmd+C ×2) et « Accessibilité » (collage auto). "
            "Accorde-les dans Réglages Système › Confidentialité et sécurité, puis relance.",
        ]
