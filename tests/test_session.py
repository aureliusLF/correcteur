from correcteur.corrections import Issue, apply_issues
from correcteur.session import Session


def lt(text, word, repl, rule="R"):
    s = text.index(word)
    return Issue(s, s + len(word), word, [repl], "msg", "grammar", rule)


def test_merge_without_ai_keeps_lt():
    s = Session()
    t = "il est partit"
    assert [i.best for i in s.merge(t, [lt(t, "partit", "parti")])] == ["parti"]


def test_ai_suggestion_deduplicated_with_lt():
    s = Session()
    t = "il est partit ou il veut"
    s.ai_target = "il est parti où il veut"
    issues = s.merge(t, [lt(t, "partit", "parti")])
    assert [(i.original, i.best, i.source) for i in issues] == [
        ("partit", "parti", "languagetool"),
        ("ou", "où", "ia"),
    ]


def test_ai_suggestions_follow_text_edits():
    s = Session()
    s.ai_target = "il est parti où il veut"
    # l'utilisateur a déjà corrigé « partit » à la main : seule « où » reste
    issues = s.merge("il est parti ou il veut", [])
    assert [(i.original, i.best) for i in issues] == [("ou", "où")]


def test_ignore_lt_and_ai():
    s = Session()
    t = "il est partit ou il veut"
    s.ai_target = "il est partit où il veut"
    issues = s.merge(t, [lt(t, "partit", "parti")])
    for i in issues:
        s.ignore(i)
    assert s.merge(t, [lt(t, "partit", "parti")]) == []


def test_fix_all_no_overlap_and_applies_cleanly():
    s = Session()
    t = "des glace et un chat noire"
    a = Issue(0, 9, "des glace", ["de la glace"], "", "grammar", "A")
    b = Issue(4, 9, "glace", ["glaces"], "", "grammar", "B")
    c = lt(t, "noire", "noir")
    s.merge(t, [a, b, c])
    pairs = s.fix_all_pairs()
    assert len(pairs) == 2
    assert apply_issues(t, pairs) == "de la glace et un chat noir"
