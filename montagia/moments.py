"""Moments forts des rushes d'un evenement (etape Rexo de la chaine de production).

Chaque rush garde est mesure image par image (une passe ffmpeg sur l'image reduite :
luminance et nettete a 4 i/s, mouvement de camera a 12 i/s), puis decoupe en fenetres
de quelques secondes notees sur la qualite de l'image :
    nettete   (blurdetect)        un plan flou n'est jamais un moment fort
    stabilite (tremblement)       camera posee ou mouvement regulier
    exposition (luminance)        ni sombre ni brule
La meilleure fenetre de chaque rush est ensuite verifiee par Apple Vision (place des
personnes dans l'image : masque des personnes, ou silhouettes pour une mariee voilee
vue de dos) : un mariage se raconte par ses gens. On garde les meilleurs
moments, un par rush, dans l'ordre du tournage ; EffectCraft les enchaine ensuite.

Resultat dans <evenement>/.rexo/moments.json (chemins relatifs a l'evenement).
"""
from __future__ import annotations

import json
import os
import shutil
import statistics
import tempfile
import time

from . import config, effects, rushes, tools

WINDOW = 3.0            # duree d'un moment (s)
STEP = 0.5              # pas entre deux fenetres candidates (s)
STATE_FILE = os.path.join(".rexo", "moments.json")


class MomentError(RuntimeError):
    pass


def measure_series(path: str, duration: float) -> dict:
    """Mesures par image : luminance et nettete (4 i/s), mouvement (12 i/s)."""
    ffmpeg = config.ffmpeg_bin()
    if not ffmpeg:
        raise MomentError("ffmpeg introuvable")
    work = tempfile.mkdtemp(prefix="rexo-moments-")
    try:
        graph = ("[0:v]scale=480:-2,split[a][b];"
                 "[a]fps=4,signalstats,blurdetect=block_width=32:block_height=32,"
                 "metadata=print:file=meta.txt[o1];"
                 "[b]fps=12,vidstabdetect=result=motion.trf:fileformat=1:shakiness=5[o2]")
        tools.run([ffmpeg, "-hide_banner", "-v", "error", "-nostdin", "-i", path,
                   "-filter_complex", graph, "-map", "[o1]", "-f", "null", "-",
                   "-map", "[o2]", "-f", "null", "-"],
                  timeout=max(300, int(duration * 4)), cwd=work)
        with open(os.path.join(work, "meta.txt"), encoding="utf-8", errors="replace") as fh:
            frames = rushes.parse_frames(fh.read())
        with open(os.path.join(work, "motion.trf"), encoding="utf-8", errors="replace") as fh:
            motions = rushes.parse_motion(fh.read())
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return {"luma": [f.get("YAVG") for f in frames], "blur": [f.get("blur") for f in frames],
            "motion": motions}


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def window_scores(series: dict, duration: float, window: float = WINDOW, step: float = STEP) -> list:
    """Note de qualite (0 a 1) de chaque fenetre [debut, fin] du rush."""
    if duration < window:
        return []
    out = []
    start = 0.0
    while start + window <= duration + 1e-6:
        a, b = int(start * 4), int((start + window) * 4)
        lumas = [v for v in series["luma"][a:b] if v is not None]
        blurs = [v for v in series["blur"][a:b] if v is not None]
        moves = series["motion"][int(start * 12):int((start + window) * 12)]
        if lumas and blurs:
            luma, blur = statistics.median(lumas), statistics.median(blurs)
            shake = rushes.shake_index(moves, 480)
            sharp = _clamp(1 - blur / rushes.BLUR_LIMIT)
            stable = _clamp(1 - shake / rushes.SHAKE_LIMIT)
            if luma < rushes.DARK_LUMA:
                expo = _clamp((luma - rushes.BLACK_LUMA) / float(rushes.DARK_LUMA - rushes.BLACK_LUMA)) * 0.5
            elif luma > rushes.BRIGHT_LUMA:
                expo = 0.3
            else:
                expo = 1.0 - abs(luma - 120) / 150.0
            out.append({"start": round(start, 2), "end": round(start + window, 2),
                        "score": round(0.4 * sharp + 0.35 * stable + 0.25 * expo, 4),
                        "luma": round(luma, 1), "blur": round(blur, 2), "shake": shake})
        start += step
    return out


TRIM_MIN = 2.0          # plus court apres coupe : on garde le rush entier (le photographe tranche)


def usable_seconds(series: dict, duration: float) -> list:
    """Chaque seconde du rush est-elle utilisable ? (ni noire ni sombre, nette, stable ;
    tremblement juge avec plus d'indulgence qu'a l'analyse d'ensemble)."""
    out = []
    for i in range(int(duration)):
        lumas = [v for v in series["luma"][i * 4:(i + 1) * 4] if v is not None]
        blurs = [v for v in series["blur"][i * 4:(i + 1) * 4] if v is not None]
        if not lumas or not blurs:
            out.append(False)
            continue
        shake = rushes.shake_index(series["motion"][i * 12:(i + 1) * 12], 480)
        out.append(statistics.median(lumas) >= rushes.DARK_LUMA
                   and statistics.median(blurs) <= rushes.BLUR_LIMIT
                   and shake <= rushes.SHAKE_LIMIT * 1.5)
    return out


def trim_range(series: dict, duration: float):
    """[entree, sortie] du rush sans son debut ni sa fin inutilisables (noir, flou,
    tremble : camera qu'on leve ou qu'on baisse), ou None s'il n'y a rien a couper ou
    si la coupe laisserait moins de TRIM_MIN secondes. Deux secondes bonnes de suite
    marquent le debut et la fin."""
    good = usable_seconds(series, duration)
    starts = [i for i in range(len(good) - 1) if good[i] and good[i + 1]]
    if not starts:
        return None
    first = starts[0]
    last = max(i for i in range(1, len(good)) if good[i] and good[i - 1])
    start, end = float(first), min(float(duration), last + 1.0)
    if end - start < TRIM_MIN or (start <= 0 and end >= duration - 0.5):
        return None
    return [round(start, 2), round(end, 2)]


def load_trims(event_dir: str) -> dict:
    """Coupes calculees avec les moments forts : {rel: [entree, sortie]}."""
    try:
        with open(os.path.join(event_dir, STATE_FILE), "r", encoding="utf-8") as fh:
            return json.load(fh).get("trims") or {}
    except (OSError, ValueError, AttributeError):
        return {}


def people_share(path: str, at: float, work: str) -> float:
    """Part de l'image occupee par des personnes (Apple Vision) a l'instant at."""
    frame = os.path.join(work, "image.jpg")
    mask = os.path.join(work, "masque.png")
    try:
        tools.run([config.ffmpeg_bin(), "-hide_banner", "-v", "error", "-nostdin", "-y",
                   "-ss", "%.2f" % at, "-i", path, "-frames:v", "1", "-vf", "scale=640:-2", frame],
                  timeout=60)
        info = effects.segment(["mask", frame, mask, "--persons"])
        # Le masque de Vision ne voit pas une mariee entierement voilee vue de dos (pas de
        # visage ni de peau) ; le detecteur de silhouettes, si. Un cadre deborde du corps :
        # on en compte la moitie.
        boxes = sum(b[2] * b[3] for b in info.get("persons") or [] if len(b) == 4)
        return min(1.0, max(float(info.get("coverage") or 0.0), 0.5 * boxes))
    except (tools.CommandError, effects.EffectError):
        return 0.0
    finally:
        for p in (frame, mask):
            if os.path.exists(p):
                os.remove(p)


def people_center(path: str, at: float, work: str):
    """Abscisse (proportion de la largeur) du centre des personnes a l'instant at, ou None.
    Chaque silhouette pese sa surface : les maries au premier plan comptent plus que des
    invites au loin ; les silhouettes minuscules (moins de 15 % de la hauteur) sont ignorees."""
    frame = os.path.join(work, "cadrage.jpg")
    mask = os.path.join(work, "cadrage.png")
    try:
        tools.run([config.ffmpeg_bin(), "-hide_banner", "-v", "error", "-nostdin", "-y",
                   "-ss", "%.2f" % max(0.0, at), "-i", path, "-frames:v", "1", "-vf", "scale=640:-2", frame],
                  timeout=60)
        boxes = [b for b in effects.segment(["mask", frame, mask, "--persons"]).get("persons") or []
                 if len(b) == 4 and float(b[3]) >= 0.15]
    except (tools.CommandError, effects.EffectError):
        return None
    finally:
        for p in (frame, mask):
            if os.path.exists(p):
                os.remove(p)
    weight = sum(float(b[2]) * float(b[3]) for b in boxes)
    if weight <= 0:
        return None
    return sum((float(b[0]) + float(b[2]) / 2) * float(b[2]) * float(b[3]) for b in boxes) / weight


def focus(moment: dict, work: str, aspect: float = 9 / 16):
    """Cadrage vertical d'un moment fort tire d'un rush horizontal : (x_debut, x_fin), les
    abscisses a garder au centre ; None si le rush remplit deja l'image (vertical, carre).
    Un ecart faible entre debut et fin devient un plan fixe (pas de panoramique inutile)."""
    width, height = moment.get("width") or 0, moment.get("height") or 0
    if not width or not height or width / float(height) <= aspect * 1.25:
        return None
    path = moment["path"]
    start, end = moment["start"] + 0.3, moment["end"] - 0.3
    first, last = people_center(path, start, work), people_center(path, end, work)
    if first is None and last is None:
        return (0.5, 0.5)
    first = last if first is None else first
    last = first if last is None else last
    if abs(first - last) < 0.06:
        first = last = (first + last) / 2
    return (round(first, 4), round(last, 4))


def candidates(event_dir: str) -> list:
    """Rushes a explorer : ceux gardes (choix du monteur ou proposition)."""
    clips = [c for c in rushes.clip_list(event_dir) if c["analyzed"] and c["kept"]
             and (c.get("duration") or 0) >= WINDOW]
    if not clips:
        raise MomentError("Aucun rush gardé assez long : analysez les rushes et gardez-en au moins un.")
    return clips


def find(event_dir: str, job=None, count: int = 6, window: float = WINDOW) -> dict:
    """Cherche les moments forts (au plus un par rush) et les enregistre."""
    log = job.add_log if job else (lambda _m: None)
    clips = candidates(event_dir)
    started = time.time()
    work = tempfile.mkdtemp(prefix="rexo-gens-")
    best = []
    trims = {}
    try:
        for i, clip in enumerate(clips):
            if job:
                job.set_progress(0.9 * i / len(clips), "Moments forts : %s (%d/%d)" % (clip["name"], i + 1, len(clips)))
            try:
                series = measure_series(clip["path"], clip["duration"])
            except (tools.CommandError, MomentError) as exc:
                log("%s : mesure impossible (%s)" % (clip["name"], exc))
                continue
            cut = trim_range(series, clip["duration"])
            if cut:
                trims[clip["rel"]] = cut
            windows = sorted(window_scores(series, clip["duration"], window), key=lambda w: -w["score"])
            if not windows:
                continue
            # Les 3 meilleures fenetres, departagees par la place des personnes
            for w in windows[:3]:
                w["people"] = round(people_share(clip["path"], (w["start"] + w["end"]) / 2, work), 3)
                w["total"] = round(w["score"] + 0.3 * _clamp(w["people"] / 0.2), 4)
            top = max(windows[:3], key=lambda w: w["total"])
            best.append(dict(top, rel=clip["rel"], name=clip["name"], shot_at=clip["shot_at"],
                             width=clip["width"], height=clip["height"]))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if not best:
        raise MomentError("Aucun moment fort trouvé dans les rushes gardés")
    chosen = sorted(best, key=lambda m: -m["total"])[:count]
    chosen.sort(key=lambda m: (m["shot_at"] or "", m["rel"], m["start"]))
    result = {"window": window, "moments": chosen, "explored": len(clips),
              "seconds": round(time.time() - started, 1), "trims": trims}
    path = os.path.join(event_dir, STATE_FILE)
    tools.ensure_parent(path)
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    os.replace(path + ".tmp", path)
    log("Moments forts : %d retenus sur %d rushes explorés en %.0f s" % (len(chosen), len(clips), result["seconds"]))
    if trims:
        log("Coupes : %d rush(es) sans leur début ou leur fin inutilisable" % len(trims))
    return result


def load(event_dir: str):
    """Moments forts deja trouves (onglet Video), sans ceux dont le rush a disparu ou
    n'est plus garde ; None s'il n'y en a pas."""
    try:
        with open(os.path.join(event_dir, STATE_FILE), "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    kept = {c["rel"] for c in rushes.clip_list(event_dir) if c["kept"]}
    data["moments"] = [m for m in data.get("moments") or [] if m.get("rel") in kept
                       and os.path.isfile(os.path.join(event_dir, m["rel"]))]
    return data if data["moments"] else None


def orientation(moments: list) -> tuple:
    """Taille du generique : celle de la majorite des rushes (vertical ou horizontal)."""
    vertical = sum(1 for m in moments if (m.get("height") or 0) > (m.get("width") or 0))
    return (1080, 1920) if vertical > len(moments) / 2.0 else (1920, 1080)
