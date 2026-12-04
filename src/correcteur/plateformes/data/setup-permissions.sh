#!/usr/bin/env bash
# À lancer UNE fois (demande ton mot de passe sudo), puis se déconnecter/reconnecter. Lancé par `correcteur-installer`.
#  - ajoute l'utilisateur au groupe `input` : lecture du clavier pour détecter Ctrl+C ×2
#  - rend /dev/uinput accessible au groupe `input` : collage automatique (Ctrl+V virtuel)
# Attention : tout programme lancé par cet utilisateur pourra lire le clavier.
set -euo pipefail
sudo usermod -aG input "$USER"
echo 'KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"' \
  | sudo tee /etc/udev/rules.d/60-correcteur-uinput.rules >/dev/null
echo uinput | sudo tee /etc/modules-load.d/correcteur-uinput.conf >/dev/null
sudo modprobe uinput
sudo udevadm control --reload-rules
sudo udevadm trigger --name-match=uinput || true
echo "✔ Fait. Déconnecte-toi puis reconnecte-toi (ou redémarre) pour que le groupe 'input' soit actif."
