"""Relecture par un LLM local (Ollama). Le résultat est toujours présenté comme une
liste de modifications à valider, jamais appliqué silencieusement."""

from __future__ import annotations

import re

import requests

from .config import Config

SYSTEM_PROMPT = """Tu es un correcteur orthographique et grammatical extrêmement rigoureux.
Corrige UNIQUEMENT : orthographe, grammaire, conjugaison, accords, homophones, ponctuation \
et typographie.
Règles strictes :
- Ne reformule pas, ne change ni le style, ni le registre, ni le vocabulaire, ni le sens.
- Ne supprime ni n'ajoute aucune information.
- Conserve exactement les retours à la ligne, la mise en forme, les noms propres, le code, \
les URL, les emojis.
- Si le texte n'est pas en français, corrige-le dans sa propre langue.
- S'il n'y a aucune faute, renvoie le texte à l'identique.
Réponds UNIQUEMENT avec le texte corrigé, entre les balises <corrige> et </corrige>, \
sans aucun commentaire."""


class LLMError(RuntimeError):
    pass


def warmup(cfg: Config) -> None:
    """Charge le modèle en mémoire en arrière-plan (sans générer) pour que la
    relecture soit immédiate quand on clique sur le bouton."""
    try:
        requests.post(
            f"{cfg.ollama_url}/api/generate",
            json={"model": cfg.ollama_model, "keep_alive": "30m"},
            timeout=cfg.llm_timeout_s,
        )
    except requests.RequestException:
        pass


def proofread(text: str, cfg: Config) -> str:
    try:
        r = requests.post(
            f"{cfg.ollama_url}/api/chat",
            json={
                "model": cfg.ollama_model,
                "stream": False,
                "think": False,
                "keep_alive": "30m",
                "options": {"temperature": 0, "top_k": 1, "seed": 0},
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": f"<texte>\n{text}\n</texte>"},
                ],
            },
            timeout=cfg.llm_timeout_s,
        )
        r.raise_for_status()
    except requests.RequestException as e:
        raise LLMError(f"Ollama injoignable ({cfg.ollama_url}) : {e}") from e
    content = r.json().get("message", {}).get("content", "")
    return extract_corrected(content, text)


def extract_corrected(content: str, original: str) -> str:
    m = re.search(r"<corrige>\n?(.*?)\n?</corrige>", content, re.DOTALL)
    out = m.group(1) if m else re.sub(r"</?texte>", "", content).strip("\n")
    # Le modèle a tendance à enlever les espaces/retours en début et fin : on les remet.
    lead = original[: len(original) - len(original.lstrip())]
    trail = original[len(original.rstrip()) :]
    return lead + out.strip() + trail
