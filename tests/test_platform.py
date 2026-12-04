"""Vérifie que le backend du système courant se charge (exécuté sur les 3 OS en CI)."""

import sys

import pytest

from correcteur.config import Config
from correcteur.plateformes import get_platform, launch_command


def test_backend_matches_os():
    plat = get_platform(Config(auto_paste=False))
    expected = {"linux": "Linux", "win32": "Windows", "darwin": "macOS"}
    key = "linux" if sys.platform.startswith("linux") else sys.platform
    assert plat.name == expected[key]
    assert plat.copy_shortcut in ("Ctrl+C ×2", "⌘C ×2")


def test_launch_command_uses_current_python():
    cmd = launch_command()
    assert cmd[1:] == ["-m", "correcteur"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows uniquement")
def test_windows_key_tokens():
    from pynput.keyboard import Key, KeyCode

    from correcteur.plateformes.windows import _token

    assert _token(Key.ctrl_l) == "ctrl_l"
    assert _token(Key.alt_gr) == "alt_r"
    assert _token(KeyCode(vk=0x43, char="\x03")) == "c"  # Ctrl+C : char = ETX
    assert _token(KeyCode(vk=0x56, char="\x16")).startswith("other:")


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS uniquement")
def test_macos_quartz_symbols_exist():
    import Quartz as Q

    for name in ("CGEventTapCreate", "CGEventCreateKeyboardEvent", "kCGEventFlagMaskCommand"):
        assert hasattr(Q, name)


def test_installer_keeps_existing_settings(tmp_path, monkeypatch):
    from correcteur import installer

    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text('java_path = "/mon/java"\n', encoding="utf-8")
    monkeypatch.setattr(installer, "CONFIG_FILE", cfg_file)
    installer.save_settings({"java_path": "/autre", "languagetool_dir": "C:\\LT"})
    import tomllib

    data = tomllib.loads(cfg_file.read_text("utf-8"))
    assert data == {"java_path": "/mon/java", "languagetool_dir": "C:\\LT"}
