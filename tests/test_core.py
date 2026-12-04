from correcteur.corrections import (
    Issue,
    apply_issues,
    diff_to_issues,
    prioritize_determiner,
    py_to_utf16_index,
    utf16_to_py_index,
)
from correcteur.llm import extract_corrected


# ----------------------------------------------------------------- offsets / application
def test_utf16_offsets_with_emoji():
    text = "a😀 bonjour"
    idx = utf16_to_py_index(text)
    # "bonjour" commence à l'offset Java 4 (a=1, 😀=2 unités, espace=1)
    assert text[idx[4] : idx[11]] == "bonjour"


def _issue(text, word, repl):
    s = text.index(word)
    return Issue(s, s + len(word), word, [repl], "")


def test_apply_issues_multiple():
    t = "Je suis aller a la plage"
    out = apply_issues(t, [(_issue(t, "aller", "allé"), "allé"), (_issue(t, " a ", " à "), " à ")])
    assert out == "Je suis allé à la plage"


def test_apply_issues_skips_stale():
    t = "il est partit"
    i = _issue(t, "partit", "parti")
    assert apply_issues("il est parti", [(i, "parti")]) == "il est parti"


def test_apply_overlap_keeps_one():
    t = "des glace"
    a = Issue(0, 9, "des glace", ["de la glace"], "")
    b = Issue(4, 9, "glace", ["glaces"], "")
    out = apply_issues(t, [(a, "de la glace"), (b, "glaces")])
    assert out in ("de la glace", "des glaces")


# ----------------------------------------------------------------- diff IA
def test_diff_to_issues_roundtrip():
    orig = "Ces enfant ont oublier leur cartable.\nIl est partit ou il voulait."
    corr = "Ces enfants ont oublié leur cartable.\nIl est parti où il voulait."
    issues = diff_to_issues(orig, corr)
    assert {(i.original, i.best) for i in issues} == {
        ("enfant", "enfants"),
        ("oublier", "oublié"),
        ("partit", "parti"),
        ("ou", "où"),
    }
    assert apply_issues(orig, [(i, i.best) for i in issues]) == corr


def test_diff_insertion_and_punctuation():
    orig = "Bonjour comment ça va"
    corr = "Bonjour, comment ça va ?"
    issues = diff_to_issues(orig, corr)
    assert apply_issues(orig, [(i, i.best) for i in issues]) == corr


def test_diff_identical_is_empty():
    assert diff_to_issues("Tout va bien.", "Tout va bien.") == []


def test_extract_corrected_restores_edges():
    assert extract_corrected("<corrige>Il est parti.</corrige>", "  Il est partit.\n") == (
        "  Il est parti.\n"
    )
    assert extract_corrected("Il est parti.", "Il est partit.") == "Il est parti."


# ----------------------------------------------------------------- priorité au déterminant
def test_determiner_kept_first():
    assert prioritize_determiner("Les dossier", ["Le dossier", "Les dossiers"]) == [
        "Les dossiers",
        "Le dossier",
    ]
    ces = prioritize_determiner("Ces enfant", ["Cette enfant", "Cet enfant", "Ces enfants"])
    assert ces[0] == "Ces enfants"
    assert prioritize_determiner("Le dossiers", ["Les dossiers", "Le dossier"])[0] == "Le dossier"
    assert prioritize_determiner("les dossier", ["le dossier", "les dossiers"])[0] == "les dossiers"
    assert prioritize_determiner("Des glace", ["De la glace", "Des glaces"])[0] == "Des glaces"


def test_determiner_stable_order_and_no_op():
    r = ["Le petit", "La petite", "Les petits", "Les petites"]
    expected = ["Les petits", "Les petites", "Le petit", "La petite"]
    assert prioritize_determiner("Les petit", r) == expected
    # pas de déterminant en tête ou un seul mot : ordre inchangé
    assert prioritize_determiner("il sont", ["ils sont", "il est"]) == ["ils sont", "il est"]
    assert prioritize_determiner("les", ["le", "la"]) == ["le", "la"]


def test_py_to_utf16_inverse_of_utf16_to_py():
    text = "a😀 b\u00a0c 🇫🇷!"
    fwd = py_to_utf16_index(text)
    back = utf16_to_py_index(text)
    assert fwd[-1] == len(text.encode("utf-16-le")) // 2
    assert all(back[fwd[i]] == i for i in range(len(text) + 1))
