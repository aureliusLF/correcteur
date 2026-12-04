"""Logique pure (sans GUI) : représentation des fautes, application, diff IA."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field


@dataclass
class Issue:
    start: int  # index en caractères Python (points de code)
    end: int
    original: str
    replacements: list[str]
    message: str
    kind: str = "grammar"  # "spelling" | "grammar" | "style" | "ai"
    rule_id: str = ""
    source: str = "languagetool"  # "languagetool" | "ia"
    extra: dict = field(default_factory=dict)

    @property
    def best(self) -> str | None:
        return self.replacements[0] if self.replacements else None


# Déterminants : quand l'accord déterminant/nom est faux, c'est le déterminant
# écrit qui fait foi (« Les dossier » -> « Les dossiers », pas « Le dossier »).
DETERMINERS = frozenset(
    """
    le la les l' un une des du de d' au aux
    ce cet cette ces mon ma mes ton ta tes son sa ses
    notre nos votre vos leur leurs
    quelques plusieurs certains certaines chaque aucun aucune
    tous toutes tout toute quel quelle quels quelles
    """.split()
)

_FIRST_WORD = re.compile(r"\s*(\w+['’]?)", re.UNICODE)


def _first_word(s: str) -> str:
    m = _FIRST_WORD.match(s)
    return m.group(1).lower().replace("’", "'") if m else ""


def prioritize_determiner(original: str, replacements: list[str]) -> list[str]:
    """Met en tête les suggestions qui conservent le déterminant d'origine.

    Ne s'applique que si la zone soulignée commence par un déterminant et
    contient au moins un autre mot ; l'ordre relatif est sinon conservé.
    """
    det = _first_word(original)
    if det not in DETERMINERS or len(original.split()) < 2:
        return replacements
    keep = [r for r in replacements if _first_word(r) == det]
    return keep + [r for r in replacements if _first_word(r) != det]


def utf16_to_py_index(text: str) -> list[int]:
    """Table : offset UTF-16 (indices Java de LanguageTool) -> index Python.

    Indispensable dès qu'il y a des emojis ou caractères hors BMP, sinon les
    corrections tombent à côté.
    """
    table: list[int] = []
    for i, ch in enumerate(text):
        table.append(i)
        if ord(ch) > 0xFFFF:
            table.append(i)  # second code unit de la paire de substitution
    table.append(len(text))
    return table


def py_to_utf16_index(text: str) -> list[int]:
    """Table : index Python -> position UTF-16 (positions des curseurs Qt)."""
    table = [0]
    for ch in text:
        table.append(table[-1] + (2 if ord(ch) > 0xFFFF else 1))
    return table


def apply_issues(text: str, issues: list[tuple[Issue, str]]) -> str:
    """Applique des remplacements (issue, texte) en partant de la fin.

    Les chevauchements sont ignorés (on garde le premier rencontré en partant de la fin).
    """
    out = text
    last_start = len(text) + 1
    for issue, repl in sorted(issues, key=lambda p: p[0].start, reverse=True):
        if issue.end > last_start:
            continue
        if out[issue.start : issue.end] != issue.original:
            continue  # le texte a bougé : on n'applique pas à l'aveugle
        out = out[: issue.start] + repl + out[issue.end :]
        last_start = issue.start
    return out


_TOKEN = re.compile(r"\w+(?:[-'’]\w+)*|\s+|[^\w\s]", re.UNICODE)


def _tokens(text: str) -> list[tuple[int, int, str]]:
    return [(m.start(), m.end(), m.group()) for m in _TOKEN.finditer(text)]


def diff_to_issues(original: str, corrected: str) -> list[Issue]:
    """Transforme une correction complète (IA) en liste de modifications locales.

    Chaque différence devient une Issue que l'utilisateur accepte ou non : l'IA ne
    modifie jamais le texte sans que le changement soit visible.
    """
    a = _tokens(original)
    b = _tokens(corrected)
    sm = difflib.SequenceMatcher(a=[t[2] for t in a], b=[t[2] for t in b], autojunk=False)
    issues: list[Issue] = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        new = "".join(t[2] for t in b[j1:j2])
        if i1 < i2:
            start, end = a[i1][0], a[i2 - 1][1]
        else:  # insertion pure : ancrée à la position courante
            start = end = a[i1][0] if i1 < len(a) else len(original)
        old = original[start:end]
        if old == new:
            continue
        issues.append(
            Issue(
                start=start,
                end=end,
                original=old,
                replacements=[new],
                message="Suggestion de la relecture IA",
                kind="ai",
                rule_id="IA",
                source="ia",
            )
        )
    return issues


def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(a=a, b=b, autojunk=False).ratio()
