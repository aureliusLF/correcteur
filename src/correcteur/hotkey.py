"""Détection du double « copier » (Ctrl+C ×2, ou Cmd+C ×2 sur Mac), indépendante du système.

Les backends (evdev, crochet Windows, event tap macOS) traduisent leurs événements en
jetons simples : "ctrl_l", "ctrl_r", "cmd_l", "cmd_r", "alt_l", "alt_r", "shift_l",
"shift_r", "c", ou "other:<n'importe quoi>".
"""

from __future__ import annotations

CTRL = frozenset({"ctrl_l", "ctrl_r"})
CMD = frozenset({"cmd_l", "cmd_r"})
ALT = frozenset({"alt_l", "alt_r"})
SHIFT = frozenset({"shift_l", "shift_r"})


class DoubleCopyDetector:
    """Machine à états pure, testable sans clavier.

    primary : modificateur de copie (Ctrl, ou Cmd sur Mac).
    Tout autre modificateur (Alt, AltGr, et Cmd/Ctrl selon le système) annule la séquence.
    """

    def __init__(self, window_s: float = 0.5, primary: frozenset[str] = CTRL):
        self.window_s = window_s
        self.primary = primary
        self.blocking = (CTRL | CMD | ALT) - primary
        self.down: set[str] = set()
        self.last_copy: float | None = None
        self.paused = False

    def feed(self, key: str, pressed: bool, t: float, repeat: bool = False) -> bool:
        """Retourne True quand le double « copier » est détecté."""
        if not pressed:
            self.down.discard(key)
            return False
        # Une touche déjà enfoncée qui « réappuie » = répétition automatique
        if repeat or key in self.down:
            return False
        self.down.add(key)
        if key in self.primary or key in SHIFT:
            return False
        if key == "c" and (self.down & self.primary) and not (self.down & self.blocking):
            if self.last_copy is not None and t - self.last_copy <= self.window_s:
                self.last_copy = None
                return not self.paused
            self.last_copy = t
            return False
        self.last_copy = None  # n'importe quelle autre touche annule la séquence
        return False
