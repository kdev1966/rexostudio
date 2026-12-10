"""Installateur de Rexo Studio : une page web locale qui guide le photographe.

    Installer Rexo Studio.command   copie l'application dans ~/Applications/Rexo Studio,
                                    puis lance ce module avec le Python livre
    python -m montagia.installation sert la page sur http://127.0.0.1:8099 et l'ouvre

La page scanne le Mac (macOS, processeur, memoire, place libre, ce qui est deja la),
propose trois niveaux (Essentiel, Studio, Complet) et installe chaque composant sur un
clic : telechargement repris s'il est coupe, empreinte SHA-256 verifiee, applications
Craft prises chez l'editeur et verifiees (signature de l'editeur). Les composants sont
decrits dans installation/composants.json (adresses, tailles, empreintes, licences).
"""
from __future__ import annotations

import fnmatch
import glob
import hashlib
import json
import os
import platform
import plistlib
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import config

ROOT = config.PROJECT_DIR
INSTALL_DIR = os.path.join(ROOT, "installation")
MANIFEST = os.path.join(INSTALL_DIR, "composants.json")
PAGE = os.path.join(INSTALL_DIR, "page.html")
PORT = int(os.environ.get("REXO_INSTALL_PORT", "8099"))
DOWNLOADS = os.path.join(ROOT, "workspace", "cache", "telechargements")
CHUNK = 1 << 20
RETRIES = 6
APP_DIRS = ("/Applications", os.path.expanduser("~/Applications"))
LEVELS = ("essentiel", "studio", "complet")
USER_AGENT = "RexoStudio-installateur/1"


def _pause(seconds: float) -> None:
    """Attente entre deux essais de telechargement (remplacee dans les tests)."""
    time.sleep(seconds)


class InstallError(RuntimeError):
    """Erreur affichable telle quelle sur la page."""


class Cancelled(InstallError):
    pass


# --------------------------------------------------------------------------
# Manifeste et etat du Mac
# --------------------------------------------------------------------------

def load_manifest(path: str = MANIFEST) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if data.get("format") != "rexo-composants":
        raise InstallError("Manifeste des composants illisible")
    return data


def expand(dest: str) -> str:
    dest = os.path.expanduser(dest)
    return dest if os.path.isabs(dest) else os.path.join(ROOT, dest)


def _sysctl(name: str) -> str:
    try:
        return subprocess.run(["sysctl", "-n", name], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def version_tuple(text: str) -> tuple:
    return tuple(int(p) for p in re.findall(r"\d+", text or "")[:4])


def scan_system(manifest: dict) -> dict:
    """Ce qu'il faut savoir du Mac avant d'installer quoi que ce soit."""
    mac = platform.mac_ver()[0]
    arch = platform.machine()
    ram = int(_sysctl("hw.memsize") or 0)
    free = shutil.disk_usage(os.path.expanduser("~")).free
    problems, warnings = [], []
    if not mac:
        problems.append("Ce n'est pas un Mac : la version Windows viendra plus tard.")
    elif version_tuple(mac) < version_tuple(manifest.get("macos_minimum", "12.0")):
        problems.append("macOS %s est trop ancien : il faut macOS %s ou plus récent."
                        % (mac, manifest.get("macos_minimum")))
    if "macos-%s" % arch not in manifest.get("plateformes", []) and mac:
        problems.append("Ce Mac a une puce Apple (%s) : cette version de Rexo Studio est pour les Mac Intel ; "
                        "la version Apple arrive bientôt." % arch)
    if ram and ram < 8 * 1024 ** 3:
        warnings.append("%d Go de mémoire : Rexo Studio fonctionnera, mais lentement (8 Go conseillés)."
                        % round(ram / 1024 ** 3))
    return {"macos": mac, "processeur": _sysctl("machdep.cpu.brand_string") or arch, "architecture": arch,
            "memoire": ram, "libre": free, "machine": _sysctl("hw.model"),
            "problemes": problems, "avertissements": warnings, "compatible": not problems}


def app_info(name: str, bundle: str = "") -> dict:
    """Application installee : chemin, version, equipe de signature (ou {} si absente)."""
    for base in APP_DIRS:
        path = os.path.join(base, name + ".app")
        plist = os.path.join(path, "Contents", "Info.plist")
        if not os.path.isfile(plist):
            continue
        try:
            with open(plist, "rb") as fh:
                info = plistlib.load(fh)
        except (OSError, plistlib.InvalidFileException, ValueError):
            continue
        if bundle and info.get("CFBundleIdentifier") != bundle:
            continue
        return {"path": path, "version": str(info.get("CFBundleShortVersionString") or ""),
                "equipe": signing_team(path)}
    return {}


def signing_team(path: str) -> str:
    try:
        out = subprocess.run(["codesign", "-dv", path], capture_output=True, text=True, timeout=60).stderr
    except (OSError, subprocess.SubprocessError):
        return ""
    match = re.search(r"TeamIdentifier=(\S+)", out)
    return match.group(1) if match else ""


def sha256_file(path: str, progress=None, cancelled=None) -> str:
    digest = hashlib.sha256()
    size = max(1, os.path.getsize(path))
    done = 0
    with open(path, "rb") as fh:
        while True:
            block = fh.read(4 * CHUNK)
            if not block:
                break
            digest.update(block)
            done += len(block)
            if progress:
                progress(done, size)
            if cancelled and cancelled():
                raise Cancelled("Installation arrêtée")
    return digest.hexdigest()


_SHA_MEMO = {}


def _file_ok(path: str, sha: str, size: int = 0) -> bool:
    """Fichier present et conforme. La taille suffit pour un gros modele deja verifie a
    l'installation ; un binaire (petit, executable) est reverifie par empreinte."""
    if not os.path.isfile(path):
        return False
    st = os.stat(path)
    if size:
        return st.st_size == size
    key = (path, st.st_size, st.st_mtime)
    if key not in _SHA_MEMO:
        _SHA_MEMO[key] = sha256_file(path) == sha
    return _SHA_MEMO[key]


def embedkit_store() -> str:
    return config.EMBEDKIT_CACHE


EFFECT_MODELS = ("mobilesam", "migan-512", "depth-anything-v2-small")
EFFECTS_REQUIREMENTS = os.path.join(ROOT, "scripts", "effets-requirements.txt")


def embedkit_version() -> str:
    """Version d'embedkit demandee par scripts/effets-requirements.txt."""
    with open(EFFECTS_REQUIREMENTS, encoding="utf-8") as fh:
        found = re.search(r"/embedkit-([0-9][0-9.]*)-py3-none-any\.whl", fh.read())
    return found.group(1) if found else ""


def embedkit_installed() -> bool:
    """embedkit est present dans .effets/venv a la version demandee (un environnement
    installe avant le depot separe d'embedkit doit etre complete)."""
    version = embedkit_version()
    venv = os.path.dirname(os.path.dirname(config.EFFECTS_PYTHON))
    return bool(version) and bool(glob.glob(os.path.join(
        venv, "lib", "python3*", "site-packages", "embedkit-%s.dist-info" % version)))


def component_state(comp: dict, states: dict = None) -> dict:
    """{"etat": installe | manquant | ancien | attente, "detail": texte}."""
    kind = comp["type"]
    if kind in ("fichiers", "binaires_zip"):
        missing = [f for f in comp["fichiers"]
                   if not _file_ok(expand(f["dest"]), f["sha256"], f.get("taille", 0) if kind == "fichiers" else 0)]
        return {"etat": "manquant" if missing else "installe",
                "detail": "" if not missing else "%d fichier(s) à installer" % len(missing)}
    if kind == "app_dmg":
        app = comp["app"]
        info = app_info(app["nom"], app.get("bundle", ""))
        if not info:
            return {"etat": "manquant", "detail": "pas installée"}
        if info["equipe"] and info["equipe"] != app["equipe"]:
            return {"etat": "ancien", "detail": "copie non officielle (signature inattendue) : à réinstaller"}
        if version_tuple(info["version"]) < version_tuple(app["version_min"]):
            return {"etat": "ancien", "detail": "version %s, il faut %s ou plus récente" % (info["version"], app["version_min"])}
        return {"etat": "installe", "detail": "version %s" % info["version"]}
    if kind == "modele_effectcraft":
        dest = expand(comp["fichiers"][0]["dest"])
        if os.path.isfile(dest) and os.path.getsize(dest) == comp["fichiers"][0]["taille"]:
            return {"etat": "installe", "detail": ""}
        states = states or {}
        if any(states.get(r, {}).get("etat") != "installe" for r in comp.get("requiert", [])):
            return {"etat": "attente", "detail": "s'installe après EffectCraft"}
        return {"etat": "manquant", "detail": ""}
    if kind == "effets":
        ok = os.access(config.EFFECTS_PYTHON, os.X_OK) and embedkit_installed() and all(
            os.path.isdir(os.path.join(embedkit_store(), m)) for m in EFFECT_MODELS)
        return {"etat": "installe" if ok else "manquant", "detail": ""}
    return {"etat": "manquant", "detail": "type inconnu"}


def all_states(manifest: dict) -> dict:
    states = {}
    for comp in manifest["composants"]:                 # les dependances sont listees avant
        states[comp["id"]] = component_state(comp, states)
    return states


def plan(manifest: dict, level: str, extras=()) -> list:
    """Composants d'un niveau (et des niveaux inferieurs) plus les options choisies."""
    upto = LEVELS[:LEVELS.index(level) + 1] if level in LEVELS else LEVELS[:1]
    return [c["id"] for c in manifest["composants"] if c["niveau"] in upto or c["id"] in extras]


# --------------------------------------------------------------------------
# Taches d'installation (une a la fois, dans l'ordre demande)
# --------------------------------------------------------------------------

class Task(object):
    def __init__(self, comp_id: str, title: str):
        self.id, self.title = comp_id, title
        self.phase = "attente"            # attente, telechargement, verification, installation, termine, erreur
        self.done = self.total = 0
        self.speed = 0.0
        self.message = ""
        self.error = ""
        self.started = self.ended = 0.0

    def to_dict(self) -> dict:
        return {"id": self.id, "titre": self.title, "phase": self.phase, "fait": self.done, "total": self.total,
                "vitesse": round(self.speed), "message": self.message, "erreur": self.error,
                "duree": round((self.ended or time.time()) - self.started, 1) if self.started else 0}


class Installer(object):
    def __init__(self, manifest: dict):
        self.manifest = manifest
        self.by_id = {c["id"]: c for c in manifest["composants"]}
        self.tasks = {}
        self.order = []
        self.queue = queue.Queue()
        self.lock = threading.Lock()
        self.cancel_flag = threading.Event()
        self.current = ""
        self.final = None
        threading.Thread(target=self._worker, daemon=True).start()

    # -- file d'attente -----------------------------------------------------
    def enqueue(self, ids: list, accepted=()) -> list:
        added = []
        with self.lock:
            for cid in ids:
                comp = self.by_id.get(cid)
                if not comp:
                    raise InstallError("Composant inconnu : %s" % cid)
                if comp.get("accord") and cid not in accepted:
                    raise InstallError("Cochez d'abord l'accord de licence de « %s »" % comp["titre"])
                task = self.tasks.get(cid)
                if task and task.phase in ("attente", "telechargement", "verification", "installation"):
                    continue
                self.tasks[cid] = Task(cid, comp["titre"])
                if cid in self.order:
                    self.order.remove(cid)
                self.order.append(cid)
                self.queue.put(cid)
                added.append(cid)
        return added

    def cancel(self) -> None:
        self.cancel_flag.set()

    def busy(self) -> bool:
        return any(t.phase in ("attente", "telechargement", "verification", "installation")
                   for t in self.tasks.values())

    def snapshot(self) -> dict:
        with self.lock:
            return {"taches": [self.tasks[i].to_dict() for i in self.order], "en_cours": self.current,
                    "occupe": self.busy(), "final": self.final}

    def _worker(self) -> None:
        while True:
            cid = self.queue.get()
            task = self.tasks[cid]
            if self.cancel_flag.is_set():
                task.phase, task.error = "erreur", "Installation arrêtée"
                if self.queue.empty():
                    self.cancel_flag.clear()
                continue
            self.current = cid
            task.started = time.time()
            try:
                self.install(self.by_id[cid], task)
                task.phase, task.message = "termine", "Installé"
            except Cancelled as exc:
                task.phase, task.error = "erreur", str(exc)
            except (InstallError, OSError, urllib.error.URLError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
                task.phase, task.error = "erreur", str(exc)
            except Exception as exc:          # noqa: BLE001 - affiche, ne tue jamais le fil
                task.phase, task.error = "erreur", "Erreur inattendue : %s" % exc
            task.ended = time.time()
            self.current = ""
            if self.queue.empty():
                self.cancel_flag.clear()

    # -- telechargement -----------------------------------------------------
    def download(self, url: str, dest: str, task: Task, expected: int = 0) -> str:
        """Telecharge url vers dest, reprend un fichier .part interrompu ; retourne dest."""
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        part = dest + ".part"
        task.phase, task.message = "telechargement", "Téléchargement"
        last_error = None
        for attempt in range(RETRIES):
            have = os.path.getsize(part) if os.path.exists(part) else 0
            if expected and have == expected:
                break
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            if have:
                request.add_header("Range", "bytes=%d-" % have)
            try:
                with urllib.request.urlopen(request, timeout=30) as resp:
                    if have and resp.status != 206:
                        have = 0                                  # pas de reprise : on recommence
                    length = int(resp.headers.get("Content-Length") or 0)
                    task.total = expected or (have + length if length else 0)
                    task.done = have
                    window_start, window_bytes = time.time(), 0
                    with open(part, "ab" if have else "wb") as fh:
                        while True:
                            if self.cancel_flag.is_set():
                                raise Cancelled("Installation arrêtée (le téléchargement reprendra où il en était)")
                            block = resp.read(CHUNK)
                            if not block:
                                break
                            fh.write(block)
                            task.done += len(block)
                            window_bytes += len(block)
                            elapsed = time.time() - window_start
                            if elapsed >= 1.0:
                                instant = window_bytes / elapsed
                                task.speed = instant if not task.speed else 0.7 * task.speed + 0.3 * instant
                                window_start, window_bytes = time.time(), 0
                last_error = None
                if not expected or os.path.getsize(part) >= expected:
                    break
            except Cancelled:
                raise
            except (urllib.error.URLError, OSError, TimeoutError) as exc:
                last_error = exc
                task.message = "Connexion coupée : nouvel essai (%d/%d)…" % (attempt + 1, RETRIES)
                _pause(min(30, 3 * (attempt + 1)))
        if last_error is not None:
            raise InstallError("Téléchargement impossible (%s) : vérifiez la connexion, puis relancez" % last_error)
        os.replace(part, dest)
        return dest

    def verify(self, path: str, sha: str, task: Task) -> None:
        task.phase, task.message, task.done, task.total = "verification", "Vérification de l'empreinte", 0, 0

        def progress(done, size):
            task.done, task.total = done, size
        if sha256_file(path, progress, self.cancel_flag.is_set) != sha:
            os.remove(path)
            raise InstallError("Fichier abîmé ou modifié pendant le téléchargement (empreinte incorrecte) : relancez")

    def _cached(self, entry: dict, task: Task) -> str:
        """Fichier telecharge et verifie dans le cache d'installation."""
        name = entry["url"].rsplit("/", 1)[-1] or "fichier"
        dest = os.path.join(DOWNLOADS, entry["sha256"][:12] + "-" + name)
        if not (os.path.isfile(dest) and (not entry.get("taille") or os.path.getsize(dest) == entry["taille"])):
            self.download(entry["url"], dest, task, entry.get("taille", 0))
        return dest

    # -- installation par type ----------------------------------------------
    def install(self, comp: dict, task: Task) -> None:
        kind = comp["type"]
        if kind == "fichiers":
            for entry in comp["fichiers"]:
                dest = expand(entry["dest"])
                if _file_ok(dest, entry["sha256"], entry.get("taille", 0)):
                    continue
                self.download(entry["url"], dest + ".dl", task, entry.get("taille", 0))
                self.verify(dest + ".dl", entry["sha256"], task)
                os.replace(dest + ".dl", dest)
        elif kind == "binaires_zip":
            for entry in comp["fichiers"]:
                dest = expand(entry["dest"])
                if _file_ok(dest, entry["sha256"]):
                    continue
                archive = self._cached(dict(entry, sha256=entry["sha256"]), task)
                task.phase, task.message = "installation", "Décompression"
                with zipfile.ZipFile(archive) as zf:
                    data = zf.read(entry["membre"])
                if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                    os.remove(archive)
                    raise InstallError("%s : empreinte incorrecte après décompression" % entry["membre"])
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest + ".tmp", "wb") as fh:
                    fh.write(data)
                os.chmod(dest + ".tmp", 0o755)
                os.replace(dest + ".tmp", dest)
                os.remove(archive)
        elif kind == "app_dmg":
            self._install_app(comp, task)
        elif kind == "modele_effectcraft":
            self._install_effectcraft_model(comp, task)
        elif kind == "effets":
            self._install_effects(task)
        else:
            raise InstallError("Type de composant inconnu : %s" % kind)

    def _install_app(self, comp: dict, task: Task) -> None:
        app = comp["app"]
        entry = comp["fichiers"][0]
        dmg = self._cached(entry, task)
        self.verify(dmg, entry["sha256"], task)
        task.phase, task.message = "installation", "Installation de %s" % app["nom"]
        mount = tempfile.mkdtemp(prefix="rexo-dmg-")
        attached = False
        try:
            run(["hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", mount, dmg], 300)
            attached = True
            apps = [n for n in os.listdir(mount) if n.endswith(".app")]
            source = os.path.join(mount, app["nom"] + ".app") if app["nom"] + ".app" in apps else (
                os.path.join(mount, apps[0]) if apps else "")
            if not source:
                raise InstallError("Aucune application dans l'image de %s" % app["nom"])
            team = signing_team(source)
            if team != app["equipe"]:
                raise InstallError("%s n'est pas signée par l'éditeur attendu (%s) : installation refusée"
                                   % (app["nom"], team or "aucune signature"))
            target_dir = "/Applications" if os.access("/Applications", os.W_OK) else os.path.expanduser("~/Applications")
            os.makedirs(target_dir, exist_ok=True)
            target = os.path.join(target_dir, app["nom"] + ".app")
            staging = target + ".installation"
            shutil.rmtree(staging, ignore_errors=True)
            run(["ditto", source, staging], 900)
            if os.path.exists(target):
                to_trash(target)                                    # ancienne version : recuperable
            os.rename(staging, target)
        finally:
            if attached:
                subprocess.run(["hdiutil", "detach", mount, "-force"], capture_output=True, timeout=120)
            shutil.rmtree(mount, ignore_errors=True)
        os.remove(dmg)
        info = app_info(app["nom"], app.get("bundle", ""))
        if not info or info["equipe"] != app["equipe"]:
            raise InstallError("%s installée mais introuvable ou mal signée" % app["nom"])

    def _install_effectcraft_model(self, comp: dict, task: Task) -> None:
        from . import effectcraft                                  # pilote EffectCraft (local)
        if not effectcraft.installed():
            raise InstallError("Installez d'abord EffectCraft")
        entry = comp["fichiers"][0]
        path = self._cached(entry, task)
        self.verify(path, entry["sha256"], task)
        task.phase, task.message = "installation", "EffectCraft installe le modèle (il s'ouvre un instant)"
        client = effectcraft.connect(lambda m: setattr(task, "message", m))
        try:
            client.execute("roto.model.install", {"path": path, "id": comp["modele"], "wait": True})
        finally:
            effectcraft.close(client, DOWNLOADS)
        if os.path.exists(path):
            os.remove(path)

    def _install_effects(self, task: Task) -> None:
        """Environnement d'effets (.effets/venv) cree avec le Python livre, paquets a
        empreintes figees, puis les trois modeles (embedkit, empreintes verifiees)."""
        task.phase, task.message, task.total, task.done = "installation", "Préparation de Python", 7, 0
        venv = os.path.dirname(os.path.dirname(config.EFFECTS_PYTHON))
        if not os.access(config.EFFECTS_PYTHON, os.X_OK):
            run([sys.executable, "-m", "venv", venv], 300)
        task.done, task.message = 1, "Bibliothèques d'IA (ONNX Runtime, OpenCV, NumPy)"
        run([config.EFFECTS_PYTHON, "-m", "pip", "install", "-q", "--disable-pip-version-check", "--require-hashes",
             "--only-binary", ":all:", "-r", EFFECTS_REQUIREMENTS], 3600)
        env = dict(os.environ, EMBEDKIT_CACHE=embedkit_store())
        env.pop("PYTHONPATH", None)
        os.makedirs(embedkit_store(), exist_ok=True)
        for i, model in enumerate(EFFECT_MODELS):
            task.done, task.message = 2 + 2 * i, "Modèle %s" % model
            run([config.EFFECTS_PYTHON, "-m", "embedkit.cli", "models", "pull", model], 3600, env=env)
            task.done = 3 + 2 * i
            run([config.EFFECTS_PYTHON, "-m", "embedkit.cli", "models", "verify", model], 600, env=env)
        task.done = task.total

    # -- fin ----------------------------------------------------------------
    def finish(self) -> dict:
        """Verifications reelles, icone du Bureau ; resultat affiche par la page."""
        checks = []

        def check(title, func):
            try:
                detail = func()
                checks.append({"titre": title, "ok": True, "detail": detail or ""})
            except Exception as exc:          # noqa: BLE001 - chaque essai est rapporte
                checks.append({"titre": title, "ok": False, "detail": str(exc)})

        check("Moteur vidéo", lambda: run([config.ffmpeg_bin(), "-hide_banner", "-version"], 60).split("\n")[0])
        check("Détourage Apple Vision", self._check_vision)
        if os.path.isfile(os.path.join(ROOT, "models", "ggml-small.bin")):
            check("Sous-titres", lambda: (run([os.path.join(ROOT, "bin", "whisper-cli"), "--help"], 60), "prêt")[1])
        check("Icône sur le Bureau", lambda: (run(["bash", os.path.join(ROOT, "scripts", "install_launcher.sh")], 300),
                                              "« Rexo Studio » sur le Bureau")[1])
        ok = all(c["ok"] for c in checks)
        if ok:            # sinon on garde de quoi relancer l'installation
            check("Fichiers téléchargés", lambda: tidy_downloads(os.environ.get("REXO_INSTALL_SOURCE", "")))
        self.final = {"verifications": checks, "ok": ok}
        return self.final

    def _check_vision(self) -> str:
        work = tempfile.mkdtemp(prefix="rexo-essai-")
        try:
            image = os.path.join(work, "essai.png")
            run([config.ffmpeg_bin(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=320x240",
                 "-frames:v", "1", image], 60)
            run([os.path.join(ROOT, "bin", "rexo-segment"), "enhance", image, os.path.join(work, "sortie.png")], 120)
            return "prêt"
        finally:
            shutil.rmtree(work, ignore_errors=True)


def run(cmd: list, timeout: float, env=None) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env, errors="replace")
    except subprocess.TimeoutExpired as exc:
        raise InstallError("%s : trop long, arrêté" % os.path.basename(cmd[0])) from exc
    except FileNotFoundError as exc:
        raise InstallError("%s introuvable" % os.path.basename(cmd[0])) from exc
    if proc.returncode != 0:
        tail = " | ".join((proc.stderr or proc.stdout or "").strip().splitlines()[-3:])
        raise InstallError("%s a échoué : %s" % (os.path.basename(cmd[0]), tail or proc.returncode))
    return proc.stdout


def tidy_downloads(source: str) -> str:
    """Rexo installe : le dossier decompresse et l'archive telechargee ne servent plus,
    ils vont a la Corbeille (recuperables) pour qu'il ne reste qu'une icone. Seulement
    s'ils sont bien ceux de Rexo Studio (installateur et app/VERSION dedans)."""
    if not source or not os.path.isdir(source):
        return "rien à ranger"
    source = os.path.abspath(source)
    if (not os.path.isfile(os.path.join(source, "Installer Rexo Studio.command"))
            or not os.path.isfile(os.path.join(source, "app", "VERSION"))
            or os.path.abspath(ROOT).startswith(source + os.sep)):
        return "rien à ranger"
    parent = os.path.dirname(source)
    moved = [source]
    for name in sorted(os.listdir(parent)):
        if fnmatch.fnmatch(name, "RexoStudio-*macOS*.zip"):
            moved.append(os.path.join(parent, name))
    for path in moved:
        to_trash(path)
    return "archive et dossier décompressé rangés dans la Corbeille"


def to_trash(path: str) -> None:
    trash = os.path.expanduser("~/.Trash")
    os.makedirs(trash, exist_ok=True)
    name = os.path.basename(path.rstrip("/"))
    shutil.move(path, os.path.join(trash, "%s-%s" % (name, time.strftime("%Y%m%d-%H%M%S"))))


# --------------------------------------------------------------------------
# Page web locale
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    installer = None
    manifest = None

    def log_message(self, fmt, *args):  # noqa: A003
        pass

    def _allowed(self, post: bool) -> bool:
        port = self.server.server_address[1]
        hosts = {"127.0.0.1:%d" % port, "localhost:%d" % port}
        if (self.headers.get("Host") or "") not in hosts:
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin not in {"http://" + h for h in hosts}:
            return False
        return not post or (self.headers.get("Content-Type") or "").split(";")[0].strip() == "application/json"

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, code: int = 200) -> None:
        self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):  # noqa: N802
        if not self._allowed(False):
            return self._json({"erreur": "Requête refusée"}, 403)
        if self.path in ("/", "/index.html"):
            with open(PAGE, "rb") as fh:
                return self._send(200, fh.read(), "text/html; charset=utf-8")
        if self.path == "/api/scan":
            states = all_states(self.manifest)
            comps = [dict({k: c.get(k) for k in ("id", "titre", "role", "niveau", "taille", "licence", "accord",
                                                 "requiert")}, **states[c["id"]]) for c in self.manifest["composants"]]
            return self._json({"systeme": scan_system(self.manifest), "niveaux": self.manifest["niveaux"],
                               "composants": comps, "version": read_version()})
        if self.path == "/api/etat":
            return self._json(self.installer.snapshot())
        return self._json({"erreur": "Introuvable"}, 404)

    def do_POST(self):  # noqa: N802
        if not self._allowed(True):
            return self._json({"erreur": "Requête refusée"}, 403)
        length = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(length) or b"{}") if length else {}
        except ValueError:
            data = {}
        try:
            if self.path == "/api/installer":
                added = self.installer.enqueue(list(data.get("ids") or []), accepted=data.get("accords") or [])
                return self._json({"ajoutes": added})
            if self.path == "/api/arreter":
                self.installer.cancel()
                return self._json({"ok": True})
            if self.path == "/api/terminer":
                if self.installer.busy():
                    return self._json({"erreur": "Une installation est en cours"}, 409)
                return self._json(self.installer.finish())
            if self.path == "/api/ouvrir-rexo":
                subprocess.Popen(["open", os.path.expanduser("~/Desktop/Rexo Studio.app")])
                return self._json({"ok": True})
            if self.path == "/api/quitter":
                self._json({"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return None
        except InstallError as exc:
            return self._json({"erreur": str(exc)}, 400)
        return self._json({"erreur": "Introuvable"}, 404)


def read_version() -> str:
    try:
        with open(os.path.join(ROOT, "VERSION"), "r", encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return "développement"


def main() -> None:
    manifest = load_manifest()
    Handler.manifest = manifest
    Handler.installer = Installer(manifest)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    server.daemon_threads = True
    url = "http://127.0.0.1:%d/" % PORT
    print("Installation de Rexo Studio : %s (laissez cette fenêtre ouverte)" % url, flush=True)
    if not os.environ.get("REXO_INSTALL_NO_BROWSER"):
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()
    print("Installation terminée : vous pouvez fermer cette fenêtre.", flush=True)


if __name__ == "__main__":
    main()
