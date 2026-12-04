// GNOME bloque le focus des fenêtres ouvertes sans clic (anti-vol de focus).
// Cette extension lève ce blocage UNIQUEMENT pour la fenêtre du correcteur.
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

// app_id Wayland (Qt/GTK) ou WM_CLASS X11 de la fenêtre du correcteur
const APP_IDS = new Set(['io.github.correcteur.Correcteur', 'correcteur', 'Correcteur']);

export default class CorrecteurFocus extends Extension {
    enable() {
        const activate = (_display, win) => {
            if (win && APP_IDS.has(win.get_wm_class()))
                Main.activateWindow(win);
        };
        this._ids = [
            global.display.connect('window-demands-attention', activate),
            global.display.connect('window-marked-urgent', activate),
        ];
    }

    disable() {
        for (const id of this._ids ?? [])
            global.display.disconnect(id);
        this._ids = null;
    }
}
