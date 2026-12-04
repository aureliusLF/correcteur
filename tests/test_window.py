"""Test de la fenêtre Qt sans écran (QT_QPA_PLATFORM=offscreen), sur les 3 systèmes."""

import os
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from correcteur.config import Config  # noqa: E402
from correcteur.corrections import Issue  # noqa: E402
from correcteur.window import CorrectorWindow  # noqa: E402

FAUTES = {"partit": "parti", "tres": "très", "a": "à"}


class FakeLT:
    """Simule LanguageTool : signale chaque mot de FAUTES."""

    def check(self, text, language=None):
        import re

        issues = []
        for m in re.finditer(r"\w+", text):
            if m.group() in FAUTES:
                issues.append(
                    Issue(
                        m.start(),
                        m.end(),
                        m.group(),
                        [FAUTES[m.group()]],
                        "faute",
                        "spelling",
                        "FAKE",
                    )
                )
        return issues, "fr"


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def wait_for(qapp, cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def win(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr("correcteur.config.DICTIONARY_FILE", tmp_path / "dico.txt")
    ready = threading.Event()
    ready.set()
    cfg = Config(ai_warmup=False)
    w = CorrectorWindow(cfg, FakeLT(), ready, can_paste=True)
    yield w
    w.deleteLater()


def test_check_fix_all_keeps_emoji_and_nbsp(qapp, win):
    text = "Il est partit 😀 a la plage : il fait tres beau.\nFin"
    win.open_with(text)
    assert wait_for(qapp, lambda: len(win.session.issues) == 3)
    assert win.listw.count() == 3
    win.fix_all()
    expected = "Il est parti 😀 à la plage : il fait très beau.\nFin"
    assert win.text() == expected  # insécable et emoji préservés, positions justes
    assert wait_for(qapp, lambda: win.session.issues == [] and win.generation > 0)
    win.editor.undo()  # une seule étape d'annulation pour « Tout corriger »
    assert win.text() == text


def test_single_apply_after_emoji(qapp, win):
    win.open_with("😀😀 tres")
    assert wait_for(qapp, lambda: len(win.session.issues) == 1)
    issue = win.session.issues[0]
    win.apply([(issue, issue.best)])
    assert win.text() == "😀😀 très"


def test_finish_emits_text(qapp, win):
    got = []
    win.finished.connect(lambda t, p: got.append((t, p)))
    win.open_with("bonjour")
    win.finish(paste=True)
    assert got == [("bonjour", True)]
