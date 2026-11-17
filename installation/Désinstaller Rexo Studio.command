#!/bin/bash
# ---------------------------------------------------------------------------
# Desinstaller Rexo Studio : tout part a la Corbeille (recuperable tant qu'elle
# n'est pas videe). Les evenements des clients ne sont retires que si on le dit.
# Les applications Craft (gratuites, de l'editeur) restent : elles servent aussi
# sans Rexo Studio ; on les retire depuis le dossier Applications si on le veut.
# ---------------------------------------------------------------------------
set -u
APP="$HOME/Applications/Rexo Studio"
DATA="$HOME/RexoStudio"
ICON="$HOME/Desktop/Rexo Studio.app"
TRASH="$HOME/.Trash"
STAMP="$(date +%Y%m%d-%H%M%S)"
ORANGE=$'\033[38;5;208m'; GREEN=$'\033[32m'; BOLD=$'\033[1m'; OFF=$'\033[0m'

clear
echo ""
echo "  ${BOLD}${ORANGE}Rexo Studio${OFF}  —  désinstallation"
echo "  ------------------------------------------------------------"

if pgrep -f "Applications/Rexo Studio/.*montagia" >/dev/null 2>&1; then
  echo "  Rexo Studio est ouvert : quittez-le (bouton Quitter), puis relancez ce programme."
  read -r -p "  Appuyez sur Entrée pour fermer. " _
  exit 1
fi

answer="$(osascript -e 'button returned of (display dialog "Désinstaller Rexo Studio ?\n\nL’application, ses modèles et son icône vont à la Corbeille (récupérables tant qu’elle n’est pas vidée).\n\nVos événements (mariages, photos, rushes) sont gardés, sauf si vous choisissez de les retirer aussi." buttons {"Annuler", "Garder mes événements", "Tout retirer"} default button "Garder mes événements" with icon caution)' 2>/dev/null)"
case "$answer" in
  "Garder mes événements") keep=1 ;;
  "Tout retirer")
    confirm="$(osascript -e 'button returned of (display dialog "Retirer AUSSI tous les événements (mariages, photos, rushes, rendus) ?\n\nIls iront à la Corbeille." buttons {"Non, les garder", "Oui, tout retirer"} default button "Non, les garder" with icon stop)' 2>/dev/null)"
    [ "$confirm" = "Oui, tout retirer" ] && keep=0 || keep=1 ;;
  *) echo "  Rien n'a été modifié."; exit 0 ;;
esac

move() {  # met $1 a la Corbeille s'il existe
  [ -e "$1" ] || return 0
  local name; name="$(basename "$1")"
  mv "$1" "$TRASH/$name-$STAMP" && echo "  ${GREEN}●${OFF} Corbeille : $1"
}

move "$APP"
move "$ICON"
move "$HOME/Library/Logs/RexoStudio.log"
for m in mobilesam migan-512 depth-anything-v2-small; do
  move "$HOME/.local/share/kdev-models/embedkit/$m"
done
if [ "$keep" = 0 ]; then
  move "$DATA"
  move "$HOME/Library/Application Support/Rexo Studio"     # parametres du studio et logo
else
  echo "  Vos événements restent dans $DATA/Evenements"
  echo "  Vos paramètres (studio, logo) restent pour une prochaine installation"
fi
echo ""
echo "  Rexo Studio est désinstallé. Videz la Corbeille pour libérer la place."
osascript -e 'display notification "Tout est dans la Corbeille." with title "Rexo Studio désinstallé"' >/dev/null 2>&1
read -r -p "  Appuyez sur Entrée pour fermer. " _
