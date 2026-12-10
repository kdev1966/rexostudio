#!/bin/bash
# ---------------------------------------------------------------------------
# Installer Rexo Studio (premier lancement : clic droit -> Ouvrir).
#
# 1. copie l'application dans ~/Applications/Rexo Studio (une mise a jour remplace
#    l'application, jamais les evenements, rangés dans ~/RexoStudio/Evenements) ;
# 2. ouvre la page d'installation dans le navigateur, servie par le Python livre
#    avec Rexo Studio : la suite (logiciels, modeles, icone) se fait sur la page.
# ---------------------------------------------------------------------------
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$HERE/app"
DEST="$HOME/Applications/Rexo Studio"
DATA="$HOME/RexoStudio/Evenements"
ORANGE=$'\033[38;5;208m'; GREEN=$'\033[32m'; RED=$'\033[31m'; BOLD=$'\033[1m'; OFF=$'\033[0m'

# Rexo Studio ouvert : on propose de le fermer (bouton Quitter de l'interface),
# au lieu d'abandonner sans rien faire. 0 = ferme (ou deja ferme), 1 = reste ouvert.
REXO_RUNNING="Applications/Rexo Studio/.*montagia"
close_rexo() {
  pgrep -f "$REXO_RUNNING" >/dev/null 2>&1 || return 0
  local choice reply
  choice="$(osascript -e "button returned of (display dialog \"Rexo Studio est ouvert.\n\nLe fermer pour $1 ?\" buttons {\"Annuler\", \"Fermer Rexo Studio\"} default button \"Fermer Rexo Studio\" with icon caution)" 2>/dev/null)"
  [ "$choice" = "Fermer Rexo Studio" ] || return 1
  reply="$(curl -s --max-time 10 -X POST -H "Content-Type: application/json" -d "{}" http://127.0.0.1:8080/api/quit)"
  case "$reply" in
    *"en cours"*)
      osascript -e 'display alert "Rexo Studio travaille encore" message "Un traitement est en cours : attendez sa fin, puis relancez."' >/dev/null 2>&1
      return 1 ;;
  esac
  for _ in $(seq 1 20); do
    sleep 0.5
    pgrep -f "$REXO_RUNNING" >/dev/null 2>&1 || return 0
  done
  pkill -TERM -f "$REXO_RUNNING" 2>/dev/null       # ne repond plus : arret demande au systeme
  sleep 2
  ! pgrep -f "$REXO_RUNNING" >/dev/null 2>&1
}

clear
echo ""
echo "  ${BOLD}${ORANGE}Rexo Studio${OFF}  —  installation"
echo "  ------------------------------------------------------------"

fail() {
  echo ""
  echo "  ${RED}●${OFF} $*"
  osascript -e "display alert \"Installation de Rexo Studio impossible\" message \"$*\" as critical" >/dev/null 2>&1
  echo ""
  read -r -p "  Appuyez sur Entrée pour fermer cette fenêtre. " _
  exit 1
}

[ -d "$SRC" ] || fail "Dossier « app » introuvable à côté de l'installateur : décompressez toute l'archive."
OSV="$(sw_vers -productVersion 2>/dev/null)"
[ "${OSV%%.*}" -ge 12 ] 2>/dev/null || fail "macOS ${OSV:-?} est trop ancien : il faut macOS 12 (Monterey) ou plus récent."
ARCH="$(uname -m)"
[ "$ARCH" = "x86_64" ] || fail "Ce Mac a une puce Apple ($ARCH) : cette version de Rexo Studio est pour les Mac Intel. La version Apple arrive bientôt."

case "$HERE" in
  "$DEST"*) fail "Lancez l'installateur depuis le dossier décompressé de l'archive, pas depuis l'application installée." ;;
esac

close_rexo "l'installer ou le mettre à jour" \
  || fail "Rexo Studio est resté ouvert : fermez-le (bouton Quitter), puis relancez l'installation."

VERSION="$(cat "$SRC/VERSION" 2>/dev/null || echo "?")"
echo "  Version $VERSION -> $DEST"
mkdir -p "$DEST" "$DATA" || fail "Impossible de créer $DEST"

# Code et outils livres : remplaces. Ce qui a ete telecharge (bin/ffmpeg, models/,
# .effets/, bibliotheque/ enrichie, workspace/) reste en place.
for item in "$SRC"/* "$SRC"/.[!.]*; do
  [ -e "$item" ] || continue
  name="$(basename "$item")"
  case "$name" in
    bin|bibliotheque)
      mkdir -p "$DEST/$name"
      ditto "$item" "$DEST/$name" || fail "Copie de $name impossible" ;;
    *)
      rm -rf "$DEST/$name.nouveau"
      ditto "$item" "$DEST/$name.nouveau" || fail "Copie de $name impossible"
      rm -rf "$DEST/$name"
      mv "$DEST/$name.nouveau" "$DEST/$name" ;;
  esac
done
xattr -dr com.apple.quarantine "$DEST" 2>/dev/null
chmod +x "$DEST"/bin/* "$DEST"/start.sh "$DEST"/runtime/python/bin/* 2>/dev/null

# L'application et les donnees des clients sont separees
printf '{\n  "evenements": "~/RexoStudio/Evenements",\n  "version": "%s"\n}\n' "$VERSION" > "$DEST/reglages.json"
echo "  ${GREEN}●${OFF} Application copiée"

PY="$DEST/runtime/python/bin/python3"
[ -x "$PY" ] || fail "Python livre avec Rexo Studio introuvable : l'archive est incomplète."
echo "  ${GREEN}●${OFF} La page d'installation s'ouvre dans votre navigateur."
echo ""
echo "  ${BOLD}Laissez cette fenêtre ouverte${OFF} jusqu'à la fin de l'installation."
echo ""
# Dossier decompresse : range a la Corbeille par la page une fois tout installe
export REXO_INSTALL_SOURCE="$HERE"
cd "$DEST" || fail "Dossier $DEST inaccessible"
exec "$PY" -u -m montagia.installation
