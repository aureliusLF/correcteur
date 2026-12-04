"""Linux (Wayland ou X11) : evdev pour le clavier, uinput pour coller, systemd pour l'autostart.

Prérequis (une fois, sudo) : `correcteur-installer` propose de lancer setup-permissions.sh,
qui ajoute l'utilisateur au groupe `input` et ouvre /dev/uinput à ce groupe.
"""

from __future__ import annotations

import logging
import select
import shutil
import subprocess
import threading
import time
from importlib import resources
from pathlib import Path

from ..hotkey import CTRL, DoubleCopyDetector
from . import Platform, launch_command

log = logging.getLogger(__name__)

APP_ID = "io.github.correcteur.Correcteur"
EXT_UUID = "correcteur-focus@correcteur.local"


def _token(code: int) -> str:
    from evdev import ecodes as e

    return {
        e.KEY_LEFTCTRL: "ctrl_l",
        e.KEY_RIGHTCTRL: "ctrl_r",
        e.KEY_LEFTALT: "alt_l",
        e.KEY_RIGHTALT: "alt_r",
        e.KEY_LEFTMETA: "cmd_l",
        e.KEY_RIGHTMETA: "cmd_r",
        e.KEY_LEFTSHIFT: "shift_l",
        e.KEY_RIGHTSHIFT: "shift_r",
        e.KEY_C: "c",
    }.get(code, f"other:{code}")


class EvdevListener(threading.Thread):
    def __init__(self, detector: DoubleCopyDetector, on_trigger):
        super().__init__(daemon=True, name="hotkey-evdev")
        self.detector = detector
        self.on_trigger = on_trigger
        self.devices: dict = {}

    def _rescan(self) -> None:
        import evdev
        from evdev import ecodes as e

        for path in evdev.list_devices():
            if path in self.devices:
                continue
            try:
                dev = evdev.InputDevice(path)
            except OSError:
                continue
            keys = dev.capabilities().get(e.EV_KEY, [])
            is_kbd = e.KEY_C in keys and e.KEY_LEFTCTRL in keys and e.KEY_V in keys
            if dev.name == "correcteur-paste" or not is_kbd:
                dev.close()
                continue
            log.info("Clavier surveillé : %s (%s)", dev.name, path)
            self.devices[path] = dev

    def run(self) -> None:
        from evdev import ecodes as e

        last_scan = 0.0
        while True:
            if time.monotonic() - last_scan > 3:  # branchement à chaud
                self._rescan()
                last_scan = time.monotonic()
            if not self.devices:
                time.sleep(1)
                continue
            fds = {dev.fd: dev for dev in self.devices.values()}
            ready, _, _ = select.select(list(fds), [], [], 1.0)
            for fd in ready:
                dev = fds[fd]
                try:
                    for ev in dev.read():
                        if ev.type != e.EV_KEY:
                            continue
                        if self.detector.feed(
                            _token(ev.code), ev.value != 0, ev.timestamp(), repeat=ev.value == 2
                        ):
                            self.on_trigger()
                except OSError:
                    log.info("Clavier retiré : %s", dev.path)
                    self.devices.pop(dev.path, None)


class LinuxPlatform(Platform):
    name = "Linux"

    def __init__(self, cfg) -> None:
        super().__init__(cfg)
        self._uinput = None
        if cfg.auto_paste:
            try:
                from evdev import UInput
                from evdev import ecodes as e

                self._e = e
                self._uinput = UInput(
                    {e.EV_KEY: [e.KEY_LEFTCTRL, e.KEY_V]}, name="correcteur-paste"
                )
            except Exception as exc:  # noqa: BLE001 - pas d'accès à /dev/uinput
                log.warning("Collage automatique indisponible : %s", exc)

    def start_hotkey(self, callback) -> bool:
        self.detector = DoubleCopyDetector(self.cfg.double_press_window_s, primary=CTRL)
        listener = EvdevListener(self.detector, callback)
        listener._rescan()
        if not listener.devices:
            self.hotkey_error = (
                "Aucun clavier lisible dans /dev/input : relance `correcteur-installer` "
                "(étape permissions) puis reconnecte-toi."
            )
            return False
        listener.start()
        return True

    def read_clipboard(self) -> str | None:
        # Sous Wayland, Qt ne peut lire le presse-papiers que s'il a le focus ;
        # xclip passe par XWayland, que GNOME/KDE synchronisent, et n'en a pas besoin.
        for cmd in (
            ["xclip", "-o", "-selection", "clipboard", "-t", "UTF8_STRING"],
            ["xclip", "-o", "-selection", "clipboard"],
            ["wl-paste", "--no-newline"],
        ):
            if not shutil.which(cmd[0]):
                continue
            try:
                r = subprocess.run(cmd, capture_output=True, timeout=2)
            except subprocess.TimeoutExpired:
                continue
            if r.returncode == 0:
                return r.stdout.decode("utf-8", errors="replace")
        return None

    def bring_to_front(self, window) -> None:
        # Sous GNOME/Wayland, l'extension correcteur-focus donne le focus à cette fenêtre.
        super().bring_to_front(window)

    @property
    def can_paste(self) -> bool:
        return self._uinput is not None

    def paste(self) -> bool:
        if not self._uinput:
            return False
        e = self._e
        for code, val in ((e.KEY_LEFTCTRL, 1), (e.KEY_V, 1), (e.KEY_V, 0), (e.KEY_LEFTCTRL, 0)):
            self._uinput.write(e.EV_KEY, code, val)
            self._uinput.syn()
            time.sleep(0.02)
        return True

    # --- installation -----------------------------------------------------
    def autostart(self, enable: bool = True) -> str:
        unit_dir = Path.home() / ".config" / "systemd" / "user"
        unit = unit_dir / "correcteur.service"
        if not enable:
            subprocess.run(["systemctl", "--user", "disable", "--now", "correcteur.service"])
            unit.unlink(missing_ok=True)
            return "Démarrage automatique désactivé"
        unit_dir.mkdir(parents=True, exist_ok=True)
        cmd = " ".join(f'"{a}"' if " " in a else a for a in launch_command())
        unit.write_text(
            "[Unit]\n"
            "Description=Correcteur orthographique local (double Ctrl+C)\n"
            "PartOf=graphical-session.target\n"
            "After=graphical-session.target\n\n"
            "[Service]\n"
            f"ExecStart={cmd}\n"
            "Restart=on-failure\n"
            "RestartSec=3\n\n"
            "[Install]\n"
            "WantedBy=graphical-session.target\n",
            encoding="utf-8",
        )
        apps = Path.home() / ".local" / "share" / "applications"
        apps.mkdir(parents=True, exist_ok=True)
        (apps / f"{APP_ID}.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=Correcteur\n"
            "Comment=Corriger le texte du presse-papiers\n"
            f"Exec={cmd} --ouvrir\nIcon=accessories-text-editor\n"
            "Categories=Utility;TextTools;\n",
            encoding="utf-8",
        )
        (apps / "correcteur.desktop").unlink(missing_ok=True)  # ancien nom
        subprocess.run(["systemctl", "--user", "daemon-reload"])
        subprocess.run(["systemctl", "--user", "enable", "correcteur.service"])
        subprocess.run(["systemctl", "--user", "restart", "correcteur.service"])
        msg = "Service systemd utilisateur installé et démarré"
        if self._is_gnome():
            msg += " · " + self._install_gnome_extension()
        return msg

    @staticmethod
    def _is_gnome() -> bool:
        import os

        return "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "")

    def _install_gnome_extension(self) -> str:
        dest = Path.home() / ".local" / "share" / "gnome-shell" / "extensions" / EXT_UUID
        dest.mkdir(parents=True, exist_ok=True)
        src = resources.files("correcteur.plateformes") / "data" / EXT_UUID
        for name in ("metadata.json", "extension.js"):
            (dest / name).write_bytes((src / name).read_bytes())
        if (
            subprocess.run(["gnome-extensions", "enable", EXT_UUID], capture_output=True).returncode
            != 0
        ):
            import ast

            cur = (
                subprocess.run(
                    ["gsettings", "get", "org.gnome.shell", "enabled-extensions"],
                    capture_output=True,
                    text=True,
                )
                .stdout.strip()
                .removeprefix("@as ")
            )
            exts = ast.literal_eval(cur) if cur else []
            if EXT_UUID not in exts:
                exts.append(EXT_UUID)
                subprocess.run(
                    ["gsettings", "set", "org.gnome.shell", "enabled-extensions", str(exts)]
                )
        return "extension GNOME de focus installée (active après reconnexion)"

    def needs_permissions(self) -> bool:
        import grp
        import os

        try:
            in_group = grp.getgrnam("input").gr_gid in os.getgroups()
        except KeyError:
            in_group = False
        return not (in_group and os.access("/dev/uinput", os.W_OK))

    def setup_permissions(self) -> bool:
        script = resources.files("correcteur.plateformes") / "data" / "setup-permissions.sh"
        with resources.as_file(script) as path:
            return subprocess.run(["bash", str(path)]).returncode == 0

    def post_install_notes(self) -> list[str]:
        notes = []
        if self.needs_permissions():
            notes.append("Déconnecte-toi puis reconnecte-toi pour activer le groupe `input`.")
        if self._is_gnome():
            notes.append("L'extension GNOME de focus sera chargée à la prochaine connexion.")
        return notes
