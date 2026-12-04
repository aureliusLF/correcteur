# correcteur

Correcteur orthographique et grammatical **100 % local**, à la Reverso, pour **Linux, Windows et macOS** :
sélectionne un texte n'importe où, fais **Ctrl+C deux fois** (**⌘C deux fois** sur Mac), une fenêtre s'ouvre avec les fautes soulignées.

- **LanguageTool** (serveur local, port 8081) + **n-grammes français** pour les confusions (a/à, ou/où, ces/ses…) : déterministe, sans hallucination.
- **Relecture IA** facultative (bouton / Ctrl+I) via **Ollama** (`qwen3.5:9b`). Chaque modification de l'IA est affichée séparément et doit être acceptée : rien n'est changé en douce.
- Rien ne sort de la machine.

## Installation

Prérequis : [uv](https://docs.astral.sh/uv/) et, pour la relecture IA, [Ollama](https://ollama.com).
Java n'est pas nécessaire : l'installateur télécharge un JRE si aucun Java 17+ n'est trouvé.

```bash
git clone https://github.com/aureliusLF/correcteur.git && cd correcteur
uv sync
uv run correcteur-installer
```

L'installateur : Java → LanguageTool (~250 Mo) → n-grammes FR (1,8 Go, facultatif) → vérifie Ollama → démarrage automatique.

| | Ce qu'il faut faire en plus |
|---|---|
| **Linux** | Accepter l'étape « permissions » (sudo : groupe `input` + `/dev/uinput`), puis **se déconnecter/reconnecter**. Sous GNOME, une petite extension donne le focus à la fenêtre du correcteur (et à elle seule). |
| **Windows** | Rien : pas de droits administrateur. Démarrage automatique via la clé `Run` de l'utilisateur. |
| **macOS** | Au premier lancement, accorder à Python **Surveillance de l'entrée** (⌘C ×2) et **Accessibilité** (collage auto) dans *Réglages Système › Confidentialité et sécurité*, puis relancer. Démarrage via un LaunchAgent. |

Désinstaller le démarrage automatique : `uv run correcteur-installer --desinstaller`.

## Utilisation

| Action | Raccourci (⌘ au lieu de Ctrl sur Mac) |
|---|---|
| Ouvrir sur le texte copié | **Ctrl+C ×2**, l'icône de la barre système, ou `correcteur --ouvrir` |
| Remplacer le texte d'origine (copie + collage automatique) | **Ctrl+Entrée** |
| Copier seulement | Ctrl+Maj+C |
| Tout corriger | Ctrl+T |
| Relecture IA | Ctrl+I |
| Annuler une correction | Ctrl+Z |
| Fermer | Échap |

Clic dans un mot souligné → sélectionne la suggestion. Couleurs : rouge = orthographe, jaune = grammaire, bleu = style, violet = IA.
L'icône de la barre système permet de **mettre en pause** le raccourci ou de quitter. `correcteur --quitter` arrête le service.

## Configuration

`config.toml` dans le dossier de config (`~/.config/correcteur` · `%APPDATA%\correcteur` · `~/Library/Application Support/correcteur`), toutes les clés sont facultatives (voir `src/correcteur/config.py`) :
```toml
language = "auto"        # ou "fr", "en-US"…
picky = false            # true = règles de style/typo supplémentaires (ex. « 15 h »)
ollama_model = "qwen3.5:9b"
auto_paste = true        # collage automatique après « Remplacer »
double_press_window_s = 0.5
```
Mots ajoutés au dictionnaire : `dictionnaire.txt`, dans le même dossier.

## Architecture

```
src/correcteur/
├── app.py            service résident Qt, instance unique, icône de barre système
├── window.py         fenêtre de correction (PySide6, identique sur les 3 OS)
├── session.py        état d'une correction : fusion LanguageTool + IA, ignorés, « tout corriger »
├── corrections.py    logique pure : offsets UTF-16, application, diff IA
├── languagetool.py   serveur LanguageTool local
├── llm.py            relecture Ollama
├── hotkey.py         détecteur du double « copier », indépendant du système
├── installer.py      installateur multiplateforme
└── plateformes/      tout ce qui dépend de l'OS
    ├── linux.py      evdev (clavier) · xclip (presse-papiers) · uinput (collage) · systemd
    ├── windows.py    crochet clavier pynput · AttachThreadInput (focus) · SendInput · clé Run
    └── macos.py      event tap Quartz · NSApplication (focus) · CGEvent ⌘V · LaunchAgent
```

Points délicats par système :
- **Linux/Wayland** : pas d'écoute clavier globale ni de vol de focus autorisés → evdev (groupe `input`) + extension GNOME ciblée ; le presse-papiers est lu via XWayland (xclip), lisible sans focus.
- **Windows** : `SetForegroundWindow` est refusé aux processus en arrière-plan → attache temporaire à la file d'entrée du thread actif.
- **macOS** : pynput plante sur les macOS récents (appels TSM hors thread principal) → event tap Quartz direct, en écoute seule.
- Le code de détection ne lit que l'état de Ctrl/Cmd/Alt/Maj et de la touche C ; rien n'est enregistré.

## Dev

```bash
uv run pytest          # 3 OS en CI (.github/workflows/tests.yml), fenêtre Qt testée en offscreen
uv run ruff check src tests
journalctl --user -u correcteur -f       # journaux (Linux)
```
