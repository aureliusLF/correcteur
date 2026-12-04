"""État d'une correction en cours, indépendant de l'interface graphique."""

from __future__ import annotations

from .corrections import Issue, diff_to_issues


class Session:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.ai_target: str | None = None  # texte complet proposé par l'IA
        self.ignored: set[tuple[str, str]] = set()
        self.issues: list[Issue] = []

    def merge(self, text: str, lt_issues: list[Issue]) -> list[Issue]:
        """Combine les fautes LanguageTool et les suggestions IA encore valables.

        Les suggestions IA sont recalculées contre le texte courant : si l'utilisateur a
        déjà corrigé un passage (à la main ou via LanguageTool), elles disparaissent seules.
        """
        issues = [i for i in lt_issues if (i.rule_id, i.original) not in self.ignored]
        if self.ai_target is not None:
            lt_keys = {(i.start, i.end, i.best) for i in issues}
            for ai in diff_to_issues(text, self.ai_target):
                if ("IA", f"{ai.original}→{ai.best}") in self.ignored:
                    continue
                if (ai.start, ai.end, ai.best) in lt_keys:
                    continue  # même correction que LanguageTool : affichée une seule fois
                issues.append(ai)
        issues.sort(key=lambda i: (i.start, i.source != "languagetool"))
        self.issues = issues
        return issues

    def ignore(self, issue: Issue) -> None:
        if issue.source == "ia":
            self.ignored.add(("IA", f"{issue.original}→{issue.best}"))
        else:
            self.ignored.add((issue.rule_id, issue.original))

    def fix_all_pairs(self) -> list[tuple[Issue, str]]:
        """Première suggestion de chaque faute, sans chevauchement (LanguageTool prioritaire)."""
        chosen: list[tuple[Issue, str]] = []
        for i in self.issues:
            if i.best is None:
                continue
            if any(i.start < j.end and j.start < i.end for j, _ in chosen):
                continue
            chosen.append((i, i.best))
        return chosen
