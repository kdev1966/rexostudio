"""Parcours guide : l'etape en cours se deduit du dossier ; choix du photographe gardes."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from montagia import moments, parcours, studio  # noqa: E402
from montagia.jobs import Job  # noqa: E402

CLIP = {"rel": "01_Rushes/a.mp4", "analyzed": True, "kept": True}
PHOTO = {"rel": "02_Photos/p.jpg", "montage": False}
FOUND = {"moments": [{"rel": "01_Rushes/a.mp4", "start": 1.0, "end": 4.0},
                     {"rel": "01_Rushes/a.mp4", "start": 9.5, "end": 12.5}]}


def render(kind):
    return {"kind": kind, "rel": "06_Rendus/x.mp4"}


class StatusTest(unittest.TestCase):
    def setUp(self):
        self.ev = tempfile.mkdtemp(prefix="rexo-parcours-")
        self.addCleanup(shutil.rmtree, self.ev, True)
        p = mock.patch.object(parcours.filmcraft, "event_project", return_value="")
        self.project = p.start()
        self.addCleanup(p.stop)

    def todo(self, clips=(), photos=(), found=None, renders=()):
        st = parcours.status(self.ev, list(clips), list(photos), found, list(renders))
        return st["step"], st["todo"]

    def test_steps_follow_the_event_folder(self):
        self.assertEqual(self.todo(), (0, "importer"))
        self.assertEqual(self.todo([dict(CLIP, analyzed=False)]), (1, "analyser"))
        self.assertEqual(self.todo([CLIP]), (1, "garder"))
        parcours.save_flags(self.ev, {"rushes_ok": True})
        self.assertEqual(self.todo([CLIP]), (2, "chercher"))
        self.assertEqual(self.todo([CLIP], found=FOUND), (2, "valider"))
        parcours.save_flags(self.ev, {"moments_ok": True})
        self.assertEqual(self.todo([CLIP], [PHOTO], FOUND), (3, "choisir"))
        parcours.save_flags(self.ev, {"photos_ok": True})
        chosen = [dict(PHOTO, montage=True)]
        self.assertEqual(self.todo([CLIP], chosen, FOUND), (4, "preparer"))
        two = [render("Générique"), render("Teaser")]
        self.assertEqual(self.todo([CLIP], chosen, FOUND, two), (4, "completer"))     # le clip 3D manque
        self.assertEqual(self.todo([CLIP], chosen, FOUND, two + [render("Clip 3D")]), (5, "envoyer"))
        parcours.save_flags(self.ev, {"no_clip": True})
        self.assertEqual(self.todo([CLIP], chosen, FOUND, two), (5, "envoyer"))         # pas de clip voulu
        self.project.return_value = "/ev/05_Montage/Selection.fcproj"
        self.assertEqual(self.todo([CLIP], chosen, FOUND, two), (5, "fini"))

    def test_event_already_past_the_moments_is_not_sent_back_to_sorting(self):
        parcours.save_flags(self.ev, {"moments_ok": True})          # evenement d'avant cette etape
        self.assertEqual(self.todo([CLIP], [PHOTO], FOUND), (3, "choisir"))

    def test_photos_only_event_goes_to_the_end(self):
        parcours.save_flags(self.ev, {"photos_ok": True})
        self.assertEqual(self.todo([], [PHOTO]), (5, "fini"))

    def test_keep_moments_rewrites_the_list(self):
        path = os.path.join(self.ev, moments.STATE_FILE)
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as fh:
            json.dump(dict(FOUND, window=3.0), fh)
        keys = [parcours.moment_key(m) for m in FOUND["moments"]]
        self.assertEqual(keys[1], "01_Rushes/a.mp4@9.50")
        data = parcours.keep_moments(self.ev, [keys[1]])
        self.assertEqual([m["start"] for m in data["moments"]], [9.5])
        with open(path) as fh:
            self.assertEqual(json.load(fh)["window"], 3.0)
        with self.assertRaises(parcours.ParcoursError):
            parcours.keep_moments(self.ev, [])

    def test_badge_for_home_cards(self):
        with mock.patch.object(parcours, "status", return_value={"step": 2, "todo": "valider"}):
            self.assertEqual(parcours.badge(self.ev)["label"], "Moments forts à valider")


class TrimTest(unittest.TestCase):
    """Coupe du debut et de la fin inutilisables d'un rush (mesures des moments forts)."""

    @staticmethod
    def series(seconds):
        """seconds : une lettre par seconde, b = bonne, n = noire, f = floue, t = tremblee."""
        luma, blur, motion = [], [], []
        for c in seconds:
            luma += [10 if c == "n" else 120] * 4
            blur += [20 if c == "f" else 3] * 4
            motion += [((30 if i % 2 else -30) if c == "t" else 0, 0) for i in range(12)]
        return {"luma": luma, "blur": blur, "motion": motion}

    def test_dark_start_and_shaky_end_are_cut(self):
        s = self.series("nnbbbbbbtt")
        self.assertEqual(moments.trim_range(s, 10.0), [2.0, 8.0])

    def test_clean_rush_is_not_cut(self):
        self.assertIsNone(moments.trim_range(self.series("bbbbbb"), 6.0))

    def test_too_little_left_keeps_the_whole_rush(self):
        self.assertIsNone(moments.trim_range(self.series("nnnbffff"), 8.0))
        self.assertIsNone(moments.trim_range(self.series("ffff"), 4.0))

    def test_blurry_middle_is_kept(self):
        self.assertEqual(moments.trim_range(self.series("fbbffbbbn"), 9.0), [1.0, 8.0])


class PrepareAllTest(unittest.TestCase):
    def test_failure_does_not_stop_the_next_videos_and_notifies(self):
        job = Job("studio", "test")
        with mock.patch.object(studio, "generique", return_value={"path": "g.mp4"}), \
                mock.patch.object(studio, "teaser", side_effect=studio.StudioError("EffectCraft fermé")), \
                mock.patch.object(studio, "clip_drone", return_value={"path": "c.mp4"}) as clip, \
                mock.patch.object(studio, "notify") as notify:
            out = studio.prepare_all(job, "/ev", title="A & B", photo="/ev/p.jpg", animation="patio")
        self.assertEqual(sorted(out["done"]), ["clip", "generique"])
        self.assertIn("EffectCraft fermé", out["failed"]["teaser"])
        self.assertFalse(clip.call_args.kwargs["to_filmcraft"])          # FilmCraft = derniere etape
        self.assertIn("2 vidéo(s) prête(s)", notify.call_args[0][1])

    def test_only_redoes_the_asked_video(self):
        job = Job("studio", "test")
        with mock.patch.object(studio, "generique") as gen, mock.patch.object(studio, "teaser") as tz, \
                mock.patch.object(studio, "notify"):
            studio.prepare_all(job, "/ev", only=["teaser"])
        gen.assert_not_called()
        tz.assert_called_once()

    def test_all_failed_raises(self):
        job = Job("studio", "test")
        boom = studio.StudioError("non")
        with mock.patch.object(studio, "generique", side_effect=boom), \
                mock.patch.object(studio, "teaser", side_effect=boom), mock.patch.object(studio, "notify"), \
                self.assertRaises(studio.StudioError):
            studio.prepare_all(job, "/ev")


if __name__ == "__main__":
    unittest.main()
