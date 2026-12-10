"""Parcours guide d'un evenement : une etape a la fois.

    0 Importer   1 Trier   2 Moments forts   3 Photos   4 Generique & teaser   5 FilmCraft

L'etape en cours se deduit de ce qui existe deja dans le dossier de l'evenement
(rushes, analyse, moments forts, rendus, projet FilmCraft) ; seuls les choix du
photographe qui ne laissent pas de fichier sont gardes dans .rexo/parcours.json :
rushes valides, moments valides, photos validees, pas de clip 3D. Le mode expert (onglets) et le
parcours lisent et ecrivent les memes fichiers.
"""
from __future__ import annotations

import json
import os

from . import filmcraft, moments, rushes, studio

STATE_FILE = os.path.join(".rexo", "parcours.json")
STEPS = ("Importer", "Trier", "Moments forts", "Photos", "Générique & teaser", "FilmCraft")
FLAGS = ("rushes_ok", "moments_ok", "photos_ok", "no_clip")


class ParcoursError(Exception):
    pass


def load_flags(event_dir: str) -> dict:
    try:
        with open(os.path.join(event_dir, STATE_FILE), "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        data = {}
    return {k: bool(data.get(k)) for k in FLAGS}


def save_flags(event_dir: str, changes: dict) -> dict:
    flags = load_flags(event_dir)
    for key in FLAGS:
        if key in changes:
            flags[key] = bool(changes[key])
    path = os.path.join(event_dir, STATE_FILE)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(flags, fh, indent=2)
    os.replace(path + ".tmp", path)
    return flags


def keep_moments(event_dir: str, keys: list) -> dict:
    """Garde seulement les moments designes ("rel@debut"), dans l'ordre du tournage."""
    path = os.path.join(event_dir, moments.STATE_FILE)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        raise ParcoursError("Aucun moment fort à valider : lancez la recherche") from None
    wanted = set(keys or [])
    kept = [m for m in data.get("moments") or [] if moment_key(m) in wanted]
    if not kept:
        raise ParcoursError("Gardez au moins un moment pour le générique")
    data["moments"] = kept
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(path + ".tmp", path)
    return data


def moment_key(m: dict) -> str:
    return "%s@%.2f" % (m.get("rel", ""), float(m.get("start") or 0))


def status(event_dir: str, clips: list = None, photos: list = None, found=None, renders: list = None) -> dict:
    """Etape en cours et ce qu'il y a a faire. Les listes deja calculees (detail de
    l'evenement) peuvent etre passees pour ne pas relire le dossier."""
    clips = rushes.clip_list(event_dir) if clips is None else clips
    photos = rushes.photo_list(event_dir) if photos is None else photos
    found = moments.load(event_dir) if found is None else found
    renders = studio.renders(event_dir) if renders is None else renders
    flags = load_flags(event_dir)
    kinds = {r["kind"] for r in renders}
    chosen = [p for p in photos if p.get("montage")]
    want_clip = not flags["no_clip"] and bool(chosen)
    made = {"generique": "Générique" in kinds, "teaser": "Teaser" in kinds, "clip": "Clip 3D" in kinds}
    project = filmcraft.event_project(event_dir)

    if not clips and not photos:
        step, todo = 0, "importer"
    elif any(not c.get("analyzed") for c in clips):
        step, todo = 1, "analyser"
    elif clips and not (flags["rushes_ok"] or flags["moments_ok"]):     # evenement d'avant : deja plus loin
        step, todo = 1, "garder"
    elif clips and not found:
        step, todo = 2, "chercher"
    elif clips and not flags["moments_ok"]:
        step, todo = 2, "valider"
    elif not flags["photos_ok"]:
        step, todo = 3, "choisir"
    elif not (made["generique"] and made["teaser"] and (made["clip"] or not want_clip)) and clips:
        step, todo = 4, "preparer"
    elif not project:
        step, todo = (5, "envoyer") if clips else (5, "fini")
    else:
        step, todo = 5, "fini"
    if step == 4 and any(made.values()):
        todo = "completer"
    return {"step": step, "todo": todo, "steps": list(STEPS), "flags": flags, "made": made,
            "want_clip": want_clip, "filmcraft": os.path.basename(project) if project else ""}


LABELS = {"importer": "À importer", "analyser": "Rushes à analyser", "garder": "Rushes à trier", "chercher": "Moments forts à chercher",
          "valider": "Moments forts à valider", "choisir": "Photos à choisir", "preparer": "Vidéos à préparer",
          "completer": "Vidéos à compléter", "envoyer": "Prêt pour FilmCraft", "fini": "Dans FilmCraft"}


def badge(event_dir: str) -> dict:
    """Ou en est l'evenement, pour sa carte sur l'accueil."""
    try:
        st = status(event_dir)
    except (OSError, ValueError):
        return {"step": 0, "label": ""}
    return {"step": st["step"], "todo": st["todo"], "label": LABELS.get(st["todo"], "")}
