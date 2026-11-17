"""Carton de fin : logo et coordonnees du studio (Parametres), apres le generique
et le teaser.

Dessine par rexo-segment (Core Text : arabe lie et de droite a gauche, textes
mixtes) ; ffmpeg en fait une video qui suit le rendu en fondu enchaine, puis
s'eteint au noir. Rien n'est ajoute tant que le photographe n'a rempli aucun
champ (Parametres) : l'installation reste generique.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile

from . import config, effects, parametres, tools

SECONDS = 3.5          # duree du carton
CROSSFADE = 0.6        # fondu enchaine depuis la derniere image de la video
FADE_OUT = 0.8         # extinction au noir a la fin
class CartonError(Exception):
    pass


def lines(data: dict) -> list:
    """[(texte, taille relative)] du carton : studio, photographe, contact."""
    out = []
    if data.get("studio"):
        out.append((data["studio"], 1.0))
    if data.get("photographe"):
        out.append((data["photographe"], 0.62))
    contact = " · ".join(v for v in (data.get("telephone"), data.get("site")) if v)
    if contact:
        out.append((contact, 0.5))
    return out


def _probe(video: str) -> dict:
    out = tools.run([config.ffprobe_bin(), "-v", "error", "-show_entries",
                     "stream=codec_type,width,height,r_frame_rate:format=duration", "-of", "json", video],
                    timeout=60)
    info = json.loads(out or "{}")
    streams = info.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not v:
        raise CartonError("Vidéo illisible : %s" % os.path.basename(video))
    num, _, den = (v.get("r_frame_rate") or "30/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 30.0
    return {"width": int(v["width"]), "height": int(v["height"]), "fps": round(fps, 3) or 30.0,
            "duration": float(info.get("format", {}).get("duration") or 0),
            "audio": any(s.get("codec_type") == "audio" for s in streams)}


def card_image(data: dict, out_png: str, width: int, height: int) -> str:
    """Image du carton (PNG) : logo et lignes de texte, par rexo-segment."""
    logo = parametres.logo_path(data)
    texts = lines(data)
    if not (texts or logo):
        raise CartonError("Carton vide : remplissez le nom du studio ou choisissez un logo (Paramètres)")
    work = tempfile.mkdtemp(prefix="rexo-carton-")
    try:
        spec = os.path.join(work, "lignes.json")
        with open(spec, "w", encoding="utf-8") as fh:
            json.dump(texts, fh, ensure_ascii=False)
        try:
            effects.segment(["card", logo or "-", out_png, "--size", "%dx%d" % (width, height), "--lines", spec])
        except effects.EffectError as exc:
            raise CartonError("Carton de fin : %s" % exc) from exc
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return out_png


def make_card(data: dict, out: str, width: int, height: int, fps: float = 30.0,
              seconds: float = SECONDS) -> str:
    """Carton seul (MP4 sans son) qui s'eteint au noir a la fin."""
    png = out + ".png"
    try:
        card_image(data, png, width, height)
        tools.run([config.ffmpeg_bin(), "-v", "error", "-y", "-loop", "1", "-framerate", str(fps), "-t",
                   "%.2f" % seconds, "-i", png, "-vf", "fade=t=out:st=%.2f:d=%.2f,format=yuv420p" % (
                       seconds - FADE_OUT, FADE_OUT),
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-movflags", "+faststart", out],
                  timeout=300)
    finally:
        if os.path.exists(png):
            os.remove(png)
    return out


def preview(data: dict, out_png: str, width: int = 1280, height: int = 720) -> str:
    """Image du carton (apercu dans les Parametres)."""
    return card_image(data, out_png, width, height)


def append(video: str, data: dict = None, log=None) -> bool:
    """Ajoute le carton de fin a la video (remplacee sur place). False si les
    Parametres n'en demandent pas ; l'original reste intact en cas d'echec."""
    data = data or parametres.load()
    if not parametres.has_card(data):
        return False
    info = _probe(video)
    if info["duration"] <= CROSSFADE + 0.1:
        raise CartonError("Vidéo trop courte pour un carton de fin")
    folder = os.path.dirname(os.path.abspath(video))
    card = os.path.join(folder, ".carton-%d.mp4" % os.getpid())
    joined = os.path.join(folder, ".avec-carton-%d.mp4" % os.getpid())
    try:
        make_card(data, card, info["width"], info["height"], info["fps"])
        offset = info["duration"] - CROSSFADE
        total = offset + SECONDS
        graph = "[0:v]settb=AVTB,fps=%s[a];[1:v]settb=AVTB,fps=%s[b];" \
                "[a][b]xfade=transition=fade:duration=%.2f:offset=%.3f,format=yuv420p[v]" % (
                    info["fps"], info["fps"], CROSSFADE, offset)
        cmd = [config.ffmpeg_bin(), "-v", "error", "-y", "-i", video, "-i", card, "-filter_complex"]
        if info["audio"]:
            cmd += [graph + ";[0:a]apad=whole_dur=%.3f[s]" % total, "-map", "[v]", "-map", "[s]",
                    "-c:a", "aac", "-b:a", "192k"]
        else:
            cmd += [graph, "-map", "[v]"]
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-movflags", "+faststart", joined]
        tools.run(cmd, timeout=1800)
        os.replace(joined, video)
    finally:
        for path in (card, joined):
            if os.path.exists(path):
                os.remove(path)
    if log:
        log("Carton de fin ajouté (%s, %.1f s)" % (data.get("studio") or data.get("photographe") or "logo", SECONDS))
    return True
