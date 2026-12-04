"""Installateur multiplateforme : `correcteur-installer` (ou `python -m correcteur.installer`).

Étapes :
 1. Java 17+ (télécharge un JRE Temurin si aucun n'est trouvé)
 2. LanguageTool (~250 Mo) et, en option, les n-grammes français (~1,8 Go)
 3. Vérifie Ollama et le modèle de relecture IA
 4. Linux : permissions clavier (sudo) · tous : démarrage automatique
"""

from __future__ import annotations

import argparse
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path

import requests

from .config import CONFIG_FILE, DATA_DIR, Config
from .plateformes import get_platform

LT_URL = "https://languagetool.org/download/LanguageTool-stable.zip"
NGRAMS_FR_URL = "https://languagetool.org/download/ngram-data/ngrams-fr-20150913.zip"
ADOPTIUM = "https://api.adoptium.net/v3/binary/latest/21/ga/{os}/{arch}/jre/hotspot/normal/eclipse"


def say(msg: str) -> None:
    print(f"→ {msg}", flush=True)


def ask(question: str, default: bool = True, assume: bool | None = None) -> bool:
    if assume is not None:
        return assume
    if not sys.stdin.isatty():
        return default
    suffix = " [O/n] " if default else " [o/N] "
    answer = input(question + suffix).strip().lower()
    return default if not answer else answer in ("o", "oui", "y", "yes")


def download(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length", 0))
        done = 0
        with tmp.open("wb") as fh:
            for chunk in r.iter_content(1 << 20):
                fh.write(chunk)
                done += len(chunk)
                if total:
                    pct = done * 100 // total
                    print(f"\r   {done >> 20} / {total >> 20} Mo ({pct} %)", end="", flush=True)
    print()
    tmp.replace(dest)
    return dest


def extract(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as z:
            z.extractall(dest)
    else:
        with tarfile.open(archive) as t:
            t.extractall(dest, filter="data")
    archive.unlink()


# ---------------------------------------------------------------- Java
def java_version(java: str) -> int | None:
    try:
        r = subprocess.run([java, "-version"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r'version "(\d+)', r.stderr + r.stdout)
    return int(m.group(1)) if m else None


def ensure_java(cfg: Config) -> str:
    candidates = [cfg.java_path, "java"]
    bundled = sorted(
        (DATA_DIR / "jre").glob("**/bin/java.exe" if sys.platform == "win32" else "**/bin/java")
    )
    candidates += [str(p) for p in bundled]
    for java in candidates:
        v = java_version(java)
        if v and v >= 17:
            say(f"Java {v} trouvé : {java}")
            return java
    say("Java 17+ introuvable : téléchargement d'un JRE Temurin 21 (~50 Mo, adoptium.net)")
    os_name = {"win32": "windows", "darwin": "mac"}.get(sys.platform, "linux")
    machine = platform.machine().lower()
    arch = "aarch64" if machine in ("arm64", "aarch64") else "x64"
    ext = ".zip" if os_name == "windows" else ".tar.gz"
    archive = download(ADOPTIUM.format(os=os_name, arch=arch), DATA_DIR / f"jre{ext}")
    shutil.rmtree(DATA_DIR / "jre", ignore_errors=True)
    extract(archive, DATA_DIR / "jre")
    exe = "java.exe" if sys.platform == "win32" else "java"
    java = str(next((DATA_DIR / "jre").glob(f"**/bin/{exe}")))
    say(f"JRE installé : {java}")
    return java


# ---------------------------------------------------------------- LanguageTool
def ensure_languagetool(cfg: Config, ngrams: bool | None) -> None:
    lt_dir = Path(cfg.languagetool_dir).expanduser()
    if list(lt_dir.glob("LanguageTool-*/languagetool-server.jar")):
        say(f"LanguageTool déjà présent dans {lt_dir}")
    else:
        say("Téléchargement de LanguageTool (~250 Mo, languagetool.org)")
        extract(download(LT_URL, lt_dir / "lt.zip"), lt_dir)
    ng_dir = Path(cfg.ngrams_dir).expanduser()
    if (ng_dir / "fr").is_dir():
        say(f"N-grammes français déjà présents dans {ng_dir}")
    elif ask(
        "Télécharger les n-grammes français (1,8 Go, 3,5 Go sur disque) ? "
        "Ils repèrent les confusions a/à, ou/où, ces/ses…",
        True,
        ngrams,
    ):
        extract(download(NGRAMS_FR_URL, ng_dir / "ngrams-fr.zip"), ng_dir)


# ---------------------------------------------------------------- Ollama
def check_ollama(cfg: Config) -> None:
    try:
        tags = requests.get(f"{cfg.ollama_url}/api/tags", timeout=3).json()
    except requests.RequestException:
        say("Ollama ne répond pas : la relecture IA sera désactivée tant qu'il n'est pas lancé.")
        say(f"   Installe-le depuis https://ollama.com puis : ollama pull {cfg.ollama_model}")
        return
    names = {m.get("name") for m in tags.get("models", [])}
    if cfg.ollama_model in names:
        say(f"Ollama OK, modèle {cfg.ollama_model} présent")
    elif shutil.which("ollama") and ask(f"Télécharger le modèle {cfg.ollama_model} ?", True):
        subprocess.run(["ollama", "pull", cfg.ollama_model])
    else:
        say(f"Modèle absent : lance `ollama pull {cfg.ollama_model}`")


# ---------------------------------------------------------------- config
def _toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int | float):
        return str(v)
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def save_settings(values: dict) -> None:
    """Ajoute les clés absentes de config.toml sans toucher aux réglages existants."""
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    existing = tomllib.loads(CONFIG_FILE.read_text("utf-8")) if CONFIG_FILE.exists() else {}
    lines = [f"{k} = {_toml_value(v)}" for k, v in values.items() if k not in existing]
    if lines:
        with CONFIG_FILE.open("a", encoding="utf-8") as fh:
            if not existing:
                fh.write("# Configuration du correcteur (toutes les clés sont facultatives)\n")
            fh.write("\n".join(lines) + "\n")


# ---------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="correcteur-installer",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument(
        "--ngrams",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="télécharger (ou non) les n-grammes français sans demander",
    )
    ap.add_argument(
        "--sans-autostart",
        action="store_true",
        help="ne pas lancer le correcteur à l'ouverture de session",
    )
    ap.add_argument(
        "--desinstaller",
        action="store_true",
        help="retirer le démarrage automatique (les fichiers restent)",
    )
    args = ap.parse_args(argv if argv is not None else sys.argv[1:])

    cfg = Config.load()
    plat = get_platform(cfg)
    if args.desinstaller:
        say(plat.autostart(False))
        return 0

    say(f"Système : {plat.name} · config : {CONFIG_FILE}")
    java = ensure_java(cfg)
    ensure_languagetool(cfg, args.ngrams)
    save_settings(
        {"java_path": java, "languagetool_dir": cfg.languagetool_dir, "ngrams_dir": cfg.ngrams_dir}
    )
    check_ollama(cfg)

    if hasattr(plat, "needs_permissions") and plat.needs_permissions():
        say("Linux : le raccourci clavier global nécessite le groupe `input` et /dev/uinput.")
        say("   Attention : tout programme lancé par ton utilisateur pourra lire le clavier.")
        if ask("Configurer ces permissions maintenant (demande le mot de passe sudo) ?", True):
            plat.setup_permissions()

    if not args.sans_autostart:
        say(plat.autostart(True))
    for note in plat.post_install_notes():
        say(note)
    say(f"Terminé. Sélectionne un texte puis {plat.copy_shortcut}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
