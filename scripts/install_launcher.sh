#!/bin/bash
# ---------------------------------------------------------------------------
# Cree l'application "Rexo Studio" (icone a double-cliquer), sur le bureau par
# defaut :
#     ./scripts/install_launcher.sh            -> ~/Desktop/Rexo Studio.app
#     ./scripts/install_launcher.sh /Applications
#
# Au double-clic : demarre le serveur s'il ne tourne pas (sans fenetre de
# Terminal), attend qu'il reponde, puis ouvre l'interface dans le navigateur.
# S'il tourne deja, ouvre simplement l'interface. On le quitte avec le bouton
# "Quitter" de l'interface. Journal : ~/Library/Logs/RexoStudio.log
# L'ancienne icone "MontageIA.app" (meme projet, avant le renommage) est mise
# a la Corbeille si elle a ete creee par ce script.
# ---------------------------------------------------------------------------
set -eu
cd "$(dirname "$0")/.."
# Python livre avec Rexo Studio (poste installe) en priorite
[ -x runtime/python/bin/python3 ] && export PATH="$PWD/runtime/python/bin:$PATH"
PROJECT="$(pwd)"
DEST="${1:-$HOME/Desktop}"
APP="$DEST/Rexo Studio.app"
BUNDLE_ID="local.rexostudio.launcher"
OLD_APP="$DEST/MontageIA.app"
OLD_BUNDLE_ID="local.montagia.launcher"
PORT="$(python3 -c 'from montagia import config; print(config.PORT)' 2>/dev/null || echo 8080)"

# On ne remplace qu'une application creee par ce script.
if [ -e "$APP" ]; then
  if [ "$(defaults read "$APP/Contents/Info" CFBundleIdentifier 2>/dev/null)" != "$BUNDLE_ID" ]; then
    echo "$APP existe et n'a pas ete cree par Rexo Studio : rien n'est modifie." >&2
    exit 1
  fi
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
BUILD="$WORK/Rexo Studio.app"
mkdir -p "$BUILD/Contents/MacOS" "$BUILD/Contents/Resources"

# --- icone -----------------------------------------------------------------
echo "Icone..."
python3 scripts/make_icon.py "$WORK/icon.png"
ICONSET="$WORK/RexoStudio.iconset"
mkdir "$ICONSET"
for size in 16 32 128 256 512; do
  sips -z "$size" "$size" "$WORK/icon.png" --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
  double=$((size * 2))
  sips -z "$double" "$double" "$WORK/icon.png" --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$BUILD/Contents/Resources/RexoStudio.icns"

# --- description de l'application -----------------------------------------
cat > "$BUILD/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Rexo Studio</string>
  <key>CFBundleDisplayName</key><string>Rexo Studio</string>
  <key>CFBundleIdentifier</key><string>$BUNDLE_ID</string>
  <key>CFBundleExecutable</key><string>RexoStudio</string>
  <key>CFBundleIconFile</key><string>RexoStudio</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>LSUIElement</key><true/>
  <key>NSDesktopFolderUsageDescription</key><string>Pour importer les vidéos et photos posées sur le Bureau.</string>
  <key>NSDownloadsFolderUsageDescription</key><string>Pour importer les vidéos et photos reçues dans Téléchargements.</string>
  <key>NSDocumentsFolderUsageDescription</key><string>Pour importer les vidéos et photos rangées dans Documents.</string>
  <key>NSRemovableVolumesUsageDescription</key><string>Pour importer les vidéos et photos des cartes mémoire et des disques.</string>
  <key>NSNetworkVolumesUsageDescription</key><string>Pour importer les vidéos et photos d'un disque réseau.</string>
</dict>
</plist>
PLIST

# --- lanceur ----------------------------------------------------------------
# Programme compile (native/launcher.c), pas un script : macOS ne demande l'acces
# au Bureau, aux Telechargements et aux cartes memoire qu'a une application
# identifiee. Le lanceur reste le parent de Rexo, signe avec BUNDLE_ID.
LAUNCHER_BIN="bin/rexo-launcher"
[ -x "$LAUNCHER_BIN" ] || { echo "$LAUNCHER_BIN absent : ./scripts/build_native.sh" >&2; exit 1; }
cp "$LAUNCHER_BIN" "$BUILD/Contents/MacOS/RexoStudio"
chmod +x "$BUILD/Contents/MacOS/RexoStudio"
printf '%s\n%s\n' "$PROJECT" "$PORT" > "$BUILD/Contents/Resources/projet"
codesign --force --sign - --identifier "$BUNDLE_ID" "$BUILD" >/dev/null 2>&1 \
  || { echo "Signature de l'application impossible (codesign)" >&2; exit 1; }

# --- installation -----------------------------------------------------------
mkdir -p "$DEST"
rm -rf "$APP"
mv "$BUILD" "$APP"
touch "$APP"            # le Finder relit l'icone
echo "Application installee : $APP"

# Ancienne icone d'avant le renommage : a la Corbeille (recuperable), seulement
# si c'est bien celle creee par ce script.
if [ -e "$OLD_APP" ] && [ "$(defaults read "$OLD_APP/Contents/Info" CFBundleIdentifier 2>/dev/null)" = "$OLD_BUNDLE_ID" ]; then
  mv "$OLD_APP" "$HOME/.Trash/MontageIA-$(date +%Y%m%d-%H%M%S).app"
  echo "Ancienne icone MontageIA mise a la Corbeille"
fi
