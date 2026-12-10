"""Parametres du photographe : studio, photographe, contact, logo.

Rexo Studio s'installe vide de toute identite (aucun nom de studio dans l'archive) :
le photographe remplit ces champs lui-meme. Ils vivent hors de l'application et
des evenements, dans ~/Library/Application Support/Rexo Studio (REXO_PARAMS_DIR
pour une autre racine) : une mise a jour de Rexo ne les efface pas.

    parametres.json   {"studio", "photographe", "telephone", "site", "logo", "carton"}
    logo.png|jpg      copie du logo choisi (le fichier d'origine peut bouger)
"""
from __future__ import annotations

import json
import os
import shutil


FIELDS = {"studio": 60, "photographe": 60, "telephone": 30, "site": 80}   # longueur maximale
LOGO_EXT = (".png", ".jpg", ".jpeg")
LOGO_MAX = 20 * 1024 * 1024


class ParametresError(Exception):
    """Parametre refuse : message destine au photographe."""


def folder() -> str:
    return os.environ.get("REXO_PARAMS_DIR") or os.path.expanduser(
        "~/Library/Application Support/Rexo Studio")


def _file() -> str:
    return os.path.join(folder(), "parametres.json")


def load() -> dict:
    """Parametres enregistres ; champs vides et carton active par defaut."""
    data = dict.fromkeys(FIELDS, "")
    data.update(logo="", carton=True)
    try:
        with open(_file(), "r", encoding="utf-8") as fh:
            saved = json.load(fh)
    except (OSError, ValueError):
        saved = {}
    if isinstance(saved, dict):
        for key in FIELDS:
            if isinstance(saved.get(key), str):
                data[key] = saved[key]
        if isinstance(saved.get("carton"), bool):
            data["carton"] = saved["carton"]
        logo = saved.get("logo")
        if isinstance(logo, str) and logo and os.path.isfile(os.path.join(folder(), os.path.basename(logo))):
            data["logo"] = os.path.basename(logo)
    return data


def logo_path(data: dict = None) -> str:
    """Chemin du logo enregistre, ou "" s'il n'y en a pas."""
    name = (data or load()).get("logo") or ""
    return os.path.join(folder(), name) if name else ""


def _write(data: dict) -> None:
    os.makedirs(folder(), exist_ok=True)
    tmp = _file() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, _file())


def save(changes: dict) -> dict:
    """Enregistre les champs texte et le choix du carton ; le logo passe par set_logo."""
    data = load()
    for key, limit in FIELDS.items():
        if key in changes:
            value = " ".join(str(changes[key] or "").split())      # une ligne, espaces normalises
            if len(value) > limit:
                raise ParametresError("« %s » : %d caractères au plus" % (key, limit))
            data[key] = value
    if "carton" in changes:
        data["carton"] = bool(changes["carton"])
    _write(data)
    return data


def set_logo(src: str) -> dict:
    """Copie le logo choisi (PNG ou JPEG) dans le dossier des parametres."""
    src = os.path.abspath(os.path.expanduser(src or ""))
    ext = os.path.splitext(src)[1].lower()
    if ext not in LOGO_EXT:
        raise ParametresError("Logo : choisissez une image PNG ou JPEG (un PNG transparent rend le mieux)")
    if not os.path.isfile(src):
        raise ParametresError("Logo introuvable : %s" % src)
    if os.path.getsize(src) > LOGO_MAX:
        raise ParametresError("Logo trop lourd (20 Mo au plus)")
    data = load()
    os.makedirs(folder(), exist_ok=True)
    name = "logo" + (".jpg" if ext == ".jpeg" else ext)
    tmp = os.path.join(folder(), "logo-nouveau" + ext)
    shutil.copyfile(src, tmp)
    old = logo_path(data)
    if old and os.path.basename(old) != name and os.path.isfile(old):
        os.remove(old)                          # logo.jpg remplace par logo.png
    os.replace(tmp, os.path.join(folder(), name))
    data["logo"] = name
    _write(data)
    return data


def clear_logo() -> dict:
    data = load()
    old = logo_path(data)
    if old and os.path.isfile(old):
        os.remove(old)
    data["logo"] = ""
    _write(data)
    return data


def has_card(data: dict = None) -> bool:
    """Un carton de fin est-il a ajouter ? (active et au moins un nom ou un logo)"""
    data = data or load()
    return bool(data.get("carton")) and bool(data.get("studio") or data.get("photographe") or data.get("logo"))
