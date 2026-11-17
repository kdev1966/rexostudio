#!/bin/bash
# ---------------------------------------------------------------------------
# Prepare l'archive a deposer sur Google Drive (puis GitHub Releases) :
#     ./scripts/preparer_version.sh 1.0.0
#   -> dist/RexoStudio-1.0.0-macOS.zip  (+ .sha256)
#
# Contenu de l'archive (dossier « Rexo Studio ») :
#   Installer Rexo Studio.command     double-clic (la 1re fois : clic droit -> Ouvrir)
#   LISEZMOI.txt
#   app/   le code, la page d'installation, les outils compiles ici (rexo-segment,
#          rexo-launcher, whisper-cli, llama-server) et Python 3.11 autonome : rien n'est compile
#          chez le photographe, rien n'exige les outils de developpement d'Apple.
# Les gros composants (modeles, ffmpeg, applications Craft) sont telecharges par la
# page d'installation depuis leurs sources officielles (installation/composants.json).
# Refuse de fabriquer une version si un test echoue.
# ---------------------------------------------------------------------------
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
VERSION="${1:-}"
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Usage : $0 1.0.0" >&2; exit 2; }
GREEN=$'\033[32m'; RED=$'\033[31m'; OFF=$'\033[0m'
ok()   { echo "${GREEN}●${OFF} $*"; }
fail() { echo "${RED}●${OFF} $*" >&2; exit 1; }

# Python autonome livre (meme version que l'environnement d'effets)
PY_RELEASE="20261021"
PY_VERSION="3.11.17"
PY_URL="https://github.com/astral-sh/python-build-standalone/releases/download/${PY_RELEASE}/cpython-${PY_VERSION}%2B${PY_RELEASE}-x86_64-apple-darwin-install_only.tar.gz"
PY_SHA="c647c272312c03301e399f0e0fdb2b876fed213ee6985cd2d232d588a316483f"
CACHE="$HOME/Library/Caches/RexoStudio-version"
WHISPER_LICENSE="https://raw.githubusercontent.com/ggml-org/whisper.cpp/v1.9.5/LICENSE"
LLAMA_LICENSE="https://raw.githubusercontent.com/ggml-org/llama.cpp/b12428/LICENSE"

[ -z "$(git status --porcelain -- montagia server commun effects_worker vendor installation scripts start.sh)" ] \
  || fail "Des fichiers ne sont pas enregistrés dans git : faites le commit avant de préparer une version."

echo "== 1/5  Tests"
python3 -m unittest discover -s tests >/dev/null 2>&1 || fail "Des tests échouent : version refusée (python3 -m unittest discover -s tests)"
ok "Tests"

echo "== 2/5  Outils compilés (Mac Intel)"
./scripts/build_native.sh >/dev/null
for tool in rexo-segment rexo-launcher whisper-cli llama-server; do
  [ -x "bin/$tool" ] || fail "bin/$tool absent : ./scripts/build_native.sh ou ./scripts/install_models.sh"
  file "bin/$tool" | grep -q "x86_64" || fail "bin/$tool n'est pas un binaire Mac Intel"
  if otool -L "bin/$tool" | tail -n +2 | grep -v -E "^\s+/(System|usr/lib)/" | grep -q .; then
    fail "bin/$tool dépend de bibliothèques hors du système"
  fi
done
ok "rexo-segment, rexo-launcher, whisper-cli, llama-server : autonomes"

echo "== 3/5  Python $PY_VERSION autonome"
mkdir -p "$CACHE"
TAR="$CACHE/python-$PY_VERSION-$PY_RELEASE.tar.gz"
if [ ! -f "$TAR" ] || [ "$(shasum -a 256 "$TAR" | cut -d' ' -f1)" != "$PY_SHA" ]; then
  curl -fL --retry 3 -o "$TAR.part" "$PY_URL"
  [ "$(shasum -a 256 "$TAR.part" | cut -d' ' -f1)" = "$PY_SHA" ] || fail "Empreinte de Python incorrecte"
  mv "$TAR.part" "$TAR"
fi
ok "Python (SHA-256 vérifié)"

echo "== 4/5  Assemblage"
STAGE="$ROOT/dist/stage"
OUT="$STAGE/Rexo Studio"
rm -rf "$STAGE"
mkdir -p "$OUT/app/bin" "$OUT/app/runtime" "$OUT/app/LICENCES"
# Code versionne seulement (rien des evenements ni des caches)
git ls-files -z montagia server commun effects_worker vendor installation start.sh \
  scripts/install_launcher.sh scripts/make_icon.py scripts/effets-requirements.txt scripts/installer_animations.py \
  | xargs -0 -I{} ditto "{}" "$OUT/app/{}"
cp bin/rexo-segment bin/rexo-launcher bin/whisper-cli bin/llama-server "$OUT/app/bin/"
tar -xzf "$TAR" -C "$OUT/app/runtime"
rm -rf "$OUT/app/runtime/python/lib/python3.11/test" "$OUT/app/runtime/python/lib/python3.11/idlelib" \
       "$OUT/app/runtime/python/lib/python3.11/tkinter" "$OUT/app/runtime/python/lib/python3.11/turtledemo"
if [ -d bibliotheque ]; then
  ditto bibliotheque "$OUT/app/bibliotheque"
fi
echo "$VERSION" > "$OUT/app/VERSION"
curl -fsSL "$WHISPER_LICENSE" -o "$OUT/app/LICENCES/whisper.cpp.txt" || fail "Licence de whisper.cpp introuvable"
curl -fsSL "$LLAMA_LICENSE" -o "$OUT/app/LICENCES/llama.cpp.txt" || fail "Licence de llama.cpp introuvable"
cp "$OUT/app/runtime/python/lib/python3.11/LICENSE.txt" "$OUT/app/LICENCES/python.txt" 2>/dev/null || true
# A la racine : seulement l'installateur. Le desinstalleur vit dans l'application
# (Rexo Studio > Parametres > Desinstaller) : le photographe n'a rien a chercher.
mv "$OUT/app/installation/Installer Rexo Studio.command" "$OUT/"
mv "$OUT/app/installation/Désinstaller Rexo Studio.command" "$OUT/app/"
chmod +x "$OUT"/*.command "$OUT/app/"*.command "$OUT/app/start.sh" "$OUT/app/bin/"*
cat > "$OUT/LISEZMOI.txt" <<TXT
Rexo Studio $VERSION — installation

1. Double-cliquez sur « Installer Rexo Studio ».
   La première fois, macOS peut refuser de l'ouvrir : faites un CLIC DROIT sur
   « Installer Rexo Studio », choisissez « Ouvrir », puis encore « Ouvrir ».
2. Une page s'ouvre dans votre navigateur : suivez-la. Elle vérifie le Mac, vous
   laisse choisir ce qu'il faut installer, télécharge tout, puis pose l'icône
   « Rexo Studio » sur le Bureau.
3. Gardez la fenêtre du Terminal ouverte pendant l'installation. À la fin,
   l'archive et ce dossier vont à la Corbeille : il ne reste que l'icône.

Il faut un Mac Intel avec macOS 12 (Monterey) ou plus récent, et une connexion
internet pendant l'installation. Ensuite, Rexo Studio travaille sans internet :
aucune photo ni vidéo de vos clients ne quitte l'ordinateur.

Pour retirer Rexo Studio : ouvrez-le, puis ⚙ Paramètres > « Désinstaller Rexo
Studio… » (tout va à la Corbeille ; vos événements sont gardés sauf si vous
choisissez de les retirer).
TXT
ok "Assemblé dans dist/stage"

echo "== 5/5  Archive"
ZIP="$ROOT/dist/RexoStudio-$VERSION-macOS.zip"
rm -f "$ZIP" "$ZIP.sha256"
find "$STAGE" -name .DS_Store -delete
ditto -c -k --norsrc --noextattr --keepParent "$OUT" "$ZIP"
( cd "$ROOT/dist" && shasum -a 256 "$(basename "$ZIP")" > "$(basename "$ZIP").sha256" )
rm -rf "$STAGE"
ok "$(basename "$ZIP") : $(du -h "$ZIP" | cut -f1) — SHA-256 $(cut -d' ' -f1 "$ZIP.sha256")"
echo "   À déposer sur Google Drive (partage : « Tous les utilisateurs disposant du lien »)."
