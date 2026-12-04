"""Configuration : valeurs par défaut, surchargées par ~/.config/correcteur/config.toml."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

from platformdirs import user_config_path, user_data_path

# Linux : ~/.config/correcteur · Windows : %APPDATA%\correcteur
# macOS : ~/Library/Application Support/correcteur
CONFIG_DIR = user_config_path("correcteur", appauthor=False, roaming=True)
DATA_DIR = user_data_path("correcteur", appauthor=False)
CONFIG_FILE = CONFIG_DIR / "config.toml"
DICTIONARY_FILE = CONFIG_DIR / "dictionnaire.txt"


@dataclass
class Config:
    # Dossier où LanguageTool a été décompressé (contient LanguageTool-X.Y/)
    languagetool_dir: str = str(DATA_DIR / "languagetool")
    # Dossier des n-grammes (contient fr/) ; vide = pas de n-grammes
    ngrams_dir: str = str(DATA_DIR / "languagetool" / "ngrams")
    # Exécutable Java (17+) ; l'installateur en télécharge un si besoin
    java_path: str = "java"
    languagetool_port: int = 8081
    java_max_heap: str = "2g"
    # "auto" (détection), "fr", "en-US", ...
    language: str = "auto"
    preferred_languages: list[str] = field(default_factory=lambda: ["fr", "en"])
    # Mode "picky" de LanguageTool : plus de règles (style, typographie)
    picky: bool = False

    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3.5:9b"
    llm_timeout_s: float = 300.0
    # Précharger le modèle dès qu'une fenêtre de correction s'ouvre
    ai_warmup: bool = True

    # Délai max entre les deux Ctrl+C (secondes)
    double_press_window_s: float = 0.5
    # Après "Remplacer", coller automatiquement dans la fenêtre d'origine
    auto_paste: bool = True

    @classmethod
    def load(cls, path: Path = CONFIG_FILE) -> Config:
        cfg = cls()
        if path.exists():
            data = tomllib.loads(path.read_text(encoding="utf-8"))
            known = {f.name for f in fields(cls)}
            for key, value in data.items():
                if key in known:
                    setattr(cfg, key, value)
        return cfg


def load_dictionary(path: Path = DICTIONARY_FILE) -> set[str]:
    if not path.exists():
        return set()
    return {
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }


def add_to_dictionary(word: str, path: Path = DICTIONARY_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(word.strip() + "\n")
