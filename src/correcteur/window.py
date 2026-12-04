"""Fenêtre de correction (Qt / PySide6) : identique sous Linux, Windows et macOS."""

from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .config import Config, add_to_dictionary
from .corrections import Issue, apply_issues, py_to_utf16_index, similarity
from .languagetool import LanguageTool
from .llm import LLMError, proofread, warmup
from .session import Session

log = logging.getLogger(__name__)

COLORS = {"spelling": "#e01b24", "grammar": "#e5a50a", "style": "#3584e4", "ai": "#9141ac"}
KIND_LABEL = {"spelling": "Orthographe", "grammar": "Grammaire", "style": "Style", "ai": "IA"}
LANGUAGES = [
    ("auto", "Langue auto"),
    ("fr", "Français"),
    ("en-US", "English (US)"),
    ("en-GB", "English (UK)"),
    ("de-DE", "Deutsch"),
    ("es", "Español"),
]


def shown(s: str | None) -> str:
    if s is None:
        return ""
    if s == "":
        return "(supprimer)"
    if not s.strip():
        return "« espace »" if s == " " else repr(s)
    return s


class _Bridge(QObject):
    """Signaux pour revenir dans le thread GUI depuis les threads de travail."""

    check_done = Signal(int, str, object, str, object)
    ai_done = Signal(str, object, object)


class CorrectorWindow(QWidget):
    finished = Signal(str, bool)  # (texte, coller automatiquement ?)

    def __init__(self, cfg: Config, lt: LanguageTool, lt_ready: threading.Event, can_paste: bool):
        super().__init__()
        self.cfg, self.lt, self.lt_ready = cfg, lt, lt_ready
        self.can_paste = can_paste and cfg.auto_paste
        self.language = cfg.language
        self.session = Session()
        self.generation = 0
        self._row_items: list[QListWidgetItem] = []

        self.bridge = _Bridge()
        self.bridge.check_done.connect(self._check_done)
        self.bridge.ai_done.connect(self._ai_done)

        self.debounce = QTimer(self, singleShot=True)
        self.debounce.timeout.connect(self._start_check)

        self.setWindowTitle("Correcteur")
        self.setObjectName("Correcteur")
        self.resize(800, 620)
        self._build()
        self._shortcuts()

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        top = QHBoxLayout()
        self.lang_box = QComboBox(toolTip="Langue du texte")
        for code, label in LANGUAGES:
            self.lang_box.addItem(label, code)
        idx = self.lang_box.findData(self.language)
        self.lang_box.setCurrentIndex(max(idx, 0))
        self.lang_box.currentIndexChanged.connect(self._on_language)
        self.status = QLabel()
        self.busy = QProgressBar(maximumWidth=90, maximumHeight=8, textVisible=False)
        self.busy.setRange(0, 0)
        self.busy.hide()
        top.addWidget(self.lang_box)
        top.addWidget(self.status, 1)
        top.addWidget(self.busy)

        self.editor = QTextEdit(acceptRichText=False)
        self.editor.setStyleSheet("QTextEdit { font-size: 12pt; padding: 6px; }")
        self.editor.textChanged.connect(self._on_changed)
        self.editor.cursorPositionChanged.connect(self._on_cursor)

        self.listw = QListWidget()
        self.listw.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.listw.currentRowChanged.connect(self._on_row_selected)
        self.listw.setStyleSheet("QListWidget::item { border-bottom: 1px solid palette(mid); }")

        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.editor)
        split.addWidget(self.listw)
        split.setSizes([300, 220])
        split.setChildrenCollapsible(False)

        self.toast = QLabel(visible=False, wordWrap=True)
        self.toast.setStyleSheet(
            "QLabel { background: palette(highlight); color: palette(highlighted-text);"
            " border-radius: 6px; padding: 6px 10px; }"
        )
        self.toast_timer = QTimer(self, singleShot=True)
        self.toast_timer.timeout.connect(self.toast.hide)

        mod = "⌘" if self._is_mac() else "Ctrl+"
        bar = QHBoxLayout()
        self.ai_btn = QPushButton("Relecture IA", toolTip=f"{mod}I — via Ollama, en local")
        self.ai_btn.clicked.connect(self.run_ai)
        self.fix_all_btn = QPushButton("Tout corriger", toolTip=f"{mod}T")
        self.fix_all_btn.clicked.connect(self.fix_all)
        copy_btn = QPushButton("Copier", toolTip=f"{mod}Maj+C")
        copy_btn.clicked.connect(lambda: self.finish(paste=False))
        label = "Remplacer" if self.can_paste else "Copier et fermer"
        self.replace_btn = QPushButton(label, toolTip=f"{mod}Entrée", default=True)
        self.replace_btn.clicked.connect(lambda: self.finish(paste=True))
        for w in (self.ai_btn, self.fix_all_btn):
            bar.addWidget(w)
        bar.addStretch(1)
        bar.addWidget(copy_btn)
        bar.addWidget(self.replace_btn)

        root = QVBoxLayout(self)
        root.addLayout(top)
        root.addWidget(split, 1)
        root.addWidget(self.toast)
        root.addLayout(bar)

    @staticmethod
    def _is_mac() -> bool:
        import sys

        return sys.platform == "darwin"

    def _shortcuts(self) -> None:
        # Qt traduit « Ctrl » en ⌘ sur macOS
        for seq, cb in [
            ("Escape", self.hide),
            ("Ctrl+Return", lambda: self.finish(paste=True)),
            ("Ctrl+Enter", lambda: self.finish(paste=True)),
            ("Ctrl+Shift+C", lambda: self.finish(paste=False)),
            ("Ctrl+I", self.run_ai),
            ("Ctrl+T", self.fix_all),
        ]:
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(cb)

    def show_toast(self, msg: str) -> None:
        self.toast.setText(msg)
        self.toast.show()
        self.toast_timer.start(5000)

    def closeEvent(self, event) -> None:  # noqa: N802 - API Qt
        event.ignore()  # l'application reste active en arrière-plan
        self.hide()

    # ------------------------------------------------------------ ouverture
    def open_with(self, text: str) -> None:
        if self.cfg.ai_warmup:
            threading.Thread(target=warmup, args=(self.cfg,), daemon=True).start()
        self.session.reset()
        self.toast.hide()
        self.editor.setPlainText(text)  # déclenche une vérification
        self.editor.moveCursor(QTextCursor.MoveOperation.Start)
        self.editor.setFocus()
        if not text.strip():
            self.status.setText("Le presse-papiers est vide : colle ou tape un texte.")

    # ------------------------------------------------------------ texte
    def text(self) -> str:
        # toRawText garde les espaces insécables (toPlainText les remplace) ;
        # les fins de paragraphe y sont des U+2029, à raison d'une position chacune.
        return self.editor.document().toRawText().replace(" ", "\n")

    def _cursor_for(self, start: int, end: int, text: str | None = None) -> QTextCursor:
        """Curseur Qt sur [start, end[ (index Python) ; Qt compte en unités UTF-16."""
        table = py_to_utf16_index(text if text is not None else self.text())
        cur = QTextCursor(self.editor.document())
        cur.setPosition(table[start])
        cur.setPosition(table[end], QTextCursor.MoveMode.KeepAnchor)
        return cur

    def _on_language(self) -> None:
        self.language = self.lang_box.currentData()
        self.schedule_check(0)

    def _on_changed(self) -> None:
        self.generation += 1
        self.schedule_check(400)

    def schedule_check(self, delay_ms: int) -> None:
        self.debounce.start(delay_ms)

    def _start_check(self) -> None:
        text, gen, lang = self.text(), self.generation, self.language
        self.busy.show()
        if not self.lt_ready.is_set():
            self.status.setText("Démarrage de LanguageTool…")

        def work():
            try:
                if not self.lt_ready.wait(120):
                    raise RuntimeError("LanguageTool n'a pas démarré (voir les journaux)")
                issues, detected = self.lt.check(text, lang)
                self.bridge.check_done.emit(gen, text, issues, detected, None)
            except Exception as exc:  # noqa: BLE001
                log.exception("Vérification impossible")
                self.bridge.check_done.emit(gen, text, [], lang, exc)

        threading.Thread(target=work, daemon=True).start()

    def _check_done(self, gen: int, text: str, lt_issues, detected: str, error) -> None:
        if gen != self.generation:
            return  # le texte a changé entre-temps : une autre vérification arrive
        self.busy.hide()
        if error:
            self.status.setText(f"⚠ Erreur : {error}")
            return
        self.session.merge(text, lt_issues)
        self._render(text, detected)

    def _render(self, text: str, detected: str) -> None:
        issues = self.session.issues
        table = py_to_utf16_index(text)
        sels = []
        for i in issues:
            sel = QTextEdit.ExtraSelection()
            fmt = QTextCharFormat()
            fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
            fmt.setUnderlineColor(QColor(COLORS[i.kind]))
            if i.start == i.end:  # insertion pure : on souligne le caractère suivant
                fmt.setBackground(QColor(COLORS[i.kind]).lighter(170))
            sel.format = fmt
            cur = QTextCursor(self.editor.document())
            cur.setPosition(table[i.start])
            cur.setPosition(
                table[min(max(i.end, i.start + 1), len(text))], QTextCursor.MoveMode.KeepAnchor
            )
            sel.cursor = cur
            sels.append(sel)
        self._base_selections = sels
        self.editor.setExtraSelections(sels)

        self.listw.blockSignals(True)
        self.listw.clear()
        for issue in issues:
            item = QListWidgetItem(self.listw)
            row = self._make_row(issue)
            item.setSizeHint(row.sizeHint())
            self.listw.setItemWidget(item, row)
        self.listw.blockSignals(False)

        n = len(issues)
        lang = f"  ·  langue détectée : {detected}" if self.language == "auto" else ""
        if n == 0:
            self.status.setText(f"✔ Aucune faute détectée{lang}")
            self.status.setStyleSheet("color: #26a269; font-weight: bold;")
        else:
            s = "s" if n > 1 else ""
            self.status.setText(f"{n} correction{s} proposée{s}{lang}")
            self.status.setStyleSheet("")
        self.fix_all_btn.setEnabled(any(i.best is not None for i in issues))

    def _make_row(self, issue: Issue) -> QWidget:
        row = QFrame()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(8, 6, 8, 6)
        dot = QLabel()
        dot.setFixedSize(10, 10)
        dot.setStyleSheet(f"background: {COLORS[issue.kind]}; border-radius: 5px;")
        lay.addWidget(dot)
        texts = QVBoxLayout()
        title = shown(issue.original)
        if issue.best is not None:
            title += f"  →  {shown(issue.best)}"
        t = QLabel(title)
        t.setTextFormat(Qt.TextFormat.PlainText)
        t.setStyleSheet("font-weight: bold;")
        sub = QLabel(f"{KIND_LABEL[issue.kind]} · {issue.message}", wordWrap=True)
        sub.setTextFormat(Qt.TextFormat.PlainText)
        sub.setStyleSheet("color: palette(placeholder-text);")
        texts.addWidget(t)
        texts.addWidget(sub)
        lay.addLayout(texts, 1)
        for k, repl in enumerate(issue.replacements[:3]):
            b = QPushButton(shown(repl))
            if k == 0:
                b.setStyleSheet("font-weight: bold;")
            b.clicked.connect(lambda _=False, i=issue, r=repl: self.apply([(i, r)]))
            lay.addWidget(b)
        if issue.kind == "spelling":
            d = QPushButton("+", toolTip="Ajouter au dictionnaire", maximumWidth=32)
            d.clicked.connect(lambda _=False, i=issue: self.add_word(i))
            lay.addWidget(d)
        ign = QPushButton("✕", toolTip="Ignorer", maximumWidth=32)
        ign.clicked.connect(lambda _=False, i=issue: self.ignore(i))
        lay.addWidget(ign)
        return row

    # ------------------------------------------------------------ actions
    def apply(self, pairs: list[tuple[Issue, str]]) -> None:
        text = self.text()
        if apply_issues(text, pairs) == text:
            return
        table = py_to_utf16_index(text)
        cur = QTextCursor(self.editor.document())
        cur.beginEditBlock()  # une seule étape d'annulation (Ctrl+Z)
        # De la fin vers le début : les positions des fautes restantes ne bougent pas,
        # donc la table calculée sur le texte d'origine reste valable.
        last_start = len(text) + 1
        for issue, repl in sorted(pairs, key=lambda p: p[0].start, reverse=True):
            if issue.end > last_start or text[issue.start : issue.end] != issue.original:
                continue
            cur.setPosition(table[issue.start])
            cur.setPosition(table[issue.end], QTextCursor.MoveMode.KeepAnchor)
            cur.insertText(repl)
            last_start = issue.start
        cur.endEditBlock()

    def fix_all(self) -> None:
        self.apply(self.session.fix_all_pairs())

    def ignore(self, issue: Issue) -> None:
        self.session.ignore(issue)
        self.schedule_check(0)

    def add_word(self, issue: Issue) -> None:
        add_to_dictionary(issue.original)
        self.show_toast(f"« {issue.original} » ajouté au dictionnaire")
        self.schedule_check(0)

    def _on_row_selected(self, row: int) -> None:
        sels = list(getattr(self, "_base_selections", []))
        issues = self.session.issues
        if 0 <= row < len(issues):
            i = issues[row]
            sel = QTextEdit.ExtraSelection()
            fmt = QTextCharFormat()
            fmt.setBackground(QColor(53, 132, 228, 70))
            sel.format = fmt
            sel.cursor = self._cursor_for(i.start, max(i.end, min(i.start + 1, len(self.text()))))
            sels.append(sel)
            c = QTextCursor(sel.cursor)
            c.clearSelection()
            self.editor.blockSignals(True)
            self.editor.setTextCursor(c)
            self.editor.blockSignals(False)
            self.editor.ensureCursorVisible()
        self.editor.setExtraSelections(sels)

    def _on_cursor(self) -> None:
        """Clic (ou déplacement) dans un mot souligné : sélectionne la suggestion."""
        pos = self.editor.textCursor().position()
        table = py_to_utf16_index(self.text())
        for idx, i in enumerate(self.session.issues):
            if table[i.start] <= pos <= table[min(i.end, len(table) - 1)]:
                if self.listw.currentRow() != idx:
                    self.listw.blockSignals(True)
                    self.listw.setCurrentRow(idx)
                    self.listw.blockSignals(False)
                    self.listw.scrollToItem(self.listw.item(idx))
                return

    # ------------------------------------------------------------ IA
    def run_ai(self) -> None:
        text = self.text()
        if not text.strip():
            return
        self.ai_btn.setEnabled(False)
        self.ai_btn.setText("IA en cours…")
        self.busy.show()

        def work():
            try:
                self.bridge.ai_done.emit(text, proofread(text, self.cfg), None)
            except LLMError as exc:
                self.bridge.ai_done.emit(text, None, exc)

        threading.Thread(target=work, daemon=True).start()

    def _ai_done(self, text: str, out, error) -> None:
        self.ai_btn.setEnabled(True)
        self.ai_btn.setText("Relecture IA")
        self.busy.hide()
        if error:
            self.show_toast(f"IA : {error}")
            return
        if text != self.text():
            self.show_toast("Le texte a changé pendant la relecture IA : relance-la.")
            return
        if out == text:
            self.show_toast("L'IA n'a trouvé aucune faute supplémentaire")
        elif similarity(text, out) < 0.6:
            self.show_toast("⚠ L'IA a fortement réécrit le texte : vérifie chaque suggestion")
        self.session.ai_target = out
        self.schedule_check(0)

    # ------------------------------------------------------------ sortie
    def finish(self, paste: bool) -> None:
        self.finished.emit(self.text(), paste and self.can_paste)
