"""Serveur LanguageTool local : démarrage, attente, vérification d'un texte."""

from __future__ import annotations

import atexit
import logging
import subprocess
import sys
import time
from pathlib import Path

import requests

from .config import Config, load_dictionary
from .corrections import Issue, prioritize_determiner, utf16_to_py_index

log = logging.getLogger(__name__)

SPELLING_TYPES = {"misspelling"}
STYLE_TYPES = {"style", "locale-violation", "register", "typographical", "whitespace"}


class LanguageTool:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.base = f"http://127.0.0.1:{cfg.languagetool_port}/v2"
        self._proc: subprocess.Popen | None = None
        self._session = requests.Session()

    # ----- serveur -------------------------------------------------------
    def _server_jar(self) -> Path:
        root = Path(self.cfg.languagetool_dir).expanduser()
        jars = sorted(root.glob("LanguageTool-*/languagetool-server.jar"))
        if not jars:
            raise FileNotFoundError(
                f"LanguageTool introuvable dans {root}. Lance `correcteur-installer`"
            )
        return jars[-1]

    def is_up(self) -> bool:
        try:
            r = self._session.get(f"{self.base}/languages", timeout=1)
            return r.ok
        except requests.RequestException:
            return False

    def start(self) -> None:
        if self.is_up():
            log.info("LanguageTool déjà actif sur le port %s", self.cfg.languagetool_port)
            return
        jar = self._server_jar()
        cmd = [
            self.cfg.java_path,
            f"-Xmx{self.cfg.java_max_heap}",
            "-cp",
            str(jar),
            "org.languagetool.server.HTTPServer",
            "--port",
            str(self.cfg.languagetool_port),
        ]
        ngrams = Path(self.cfg.ngrams_dir).expanduser()
        if self.cfg.ngrams_dir and ngrams.is_dir() and any(ngrams.iterdir()):
            cmd += ["--languageModel", str(ngrams)]
        log.info("Démarrage de LanguageTool : %s", " ".join(cmd))
        self._proc = subprocess.Popen(
            cmd,
            cwd=jar.parent,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            # Windows : pas de fenêtre console qui clignote
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            if sys.platform == "win32"
            else 0,
        )
        atexit.register(self.stop)

    def wait_ready(self, timeout: float = 60) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.is_up():
                return True
            if self._proc and self._proc.poll() is not None:
                raise RuntimeError("Le serveur LanguageTool s'est arrêté au démarrage")
            time.sleep(0.3)
        return False

    def stop(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(5)
            except subprocess.TimeoutExpired:
                self._proc.kill()

    # ----- vérification --------------------------------------------------
    def check(self, text: str, language: str | None = None) -> tuple[list[Issue], str]:
        """Retourne (fautes, code langue détecté)."""
        if not text.strip():
            return [], language or self.cfg.language
        lang = language or self.cfg.language
        data = {"text": text, "language": lang}
        if lang == "auto":
            data["preferredLanguages"] = ",".join(self.cfg.preferred_languages)
            data["preferredVariants"] = "en-US,de-DE,pt-PT,ca-ES"
        if self.cfg.picky:
            data["level"] = "picky"
        r = self._session.post(f"{self.base}/check", data=data, timeout=60)
        r.raise_for_status()
        payload = r.json()
        detected = payload.get("language", {}).get("code", lang)

        idx = utf16_to_py_index(text)
        ignored = load_dictionary()
        issues: list[Issue] = []
        for m in payload.get("matches", []):
            start = idx[m["offset"]]
            end = idx[m["offset"] + m["length"]]
            original = text[start:end]
            rule = m.get("rule", {})
            itype = rule.get("issueType", "")
            if itype in SPELLING_TYPES:
                kind = "spelling"
                if original in ignored:
                    continue
            elif itype in STYLE_TYPES:
                kind = "style"
            else:
                kind = "grammar"
            issues.append(
                Issue(
                    start=start,
                    end=end,
                    original=original,
                    replacements=prioritize_determiner(
                        original, [r["value"] for r in m.get("replacements", [])]
                    )[:6],
                    message=m.get("message", ""),
                    kind=kind,
                    rule_id=rule.get("id", ""),
                    source="languagetool",
                )
            )
        return issues, detected
