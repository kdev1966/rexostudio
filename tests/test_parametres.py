"""Parametres du studio et carton de fin : rien par defaut, tout saisi par le photographe."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from montagia import carton, config, parametres, studio  # noqa: E402

PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d4944415478da63f8cf00000301010018dd8db40000000049454e44ae426082")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rexo-params-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.dict(os.environ, {"REXO_PARAMS_DIR": os.path.join(self.tmp, "params")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def logo(self, name="logo.png"):
        path = os.path.join(self.tmp, name)
        with open(path, "wb") as fh:
            fh.write(PNG_1PX)
        return path


class ParametresTest(Base):
    def test_empty_by_default_so_install_stays_generic(self):
        data = parametres.load()
        self.assertEqual([data[k] for k in parametres.FIELDS], ["", "", "", ""])
        self.assertEqual(data["logo"], "")
        self.assertFalse(parametres.has_card(data))           # aucun carton sans saisie

    def test_save_normalises_and_limits_fields(self):
        data = parametres.save({"studio": "  Studio   Exemple\n", "carton": False, "inconnu": "x"})
        self.assertEqual(data["studio"], "Studio Exemple")
        self.assertFalse(data["carton"])
        self.assertNotIn("inconnu", parametres.load())
        with self.assertRaises(parametres.ParametresError):
            parametres.save({"studio": "x" * 61})
        self.assertEqual(parametres.load()["studio"], "Studio Exemple")

    def test_logo_is_copied_replaced_and_cleared(self):
        src = self.logo()
        data = parametres.set_logo(src)
        os.remove(src)                                        # l'original peut disparaitre
        self.assertTrue(os.path.isfile(parametres.logo_path(data)))
        self.assertTrue(parametres.has_card(data))
        jpg = self.logo("logo.jpeg")
        data = parametres.set_logo(jpg)
        self.assertEqual(data["logo"], "logo.jpg")
        self.assertEqual(sorted(f for f in os.listdir(parametres.folder()) if f.startswith("logo")), ["logo.jpg"])
        self.assertEqual(parametres.clear_logo()["logo"], "")
        with self.assertRaises(parametres.ParametresError):
            parametres.set_logo(os.path.join(self.tmp, "logo.gif"))

    def test_card_lines(self):
        data = dict(parametres.load(), studio="S", telephone="+216", site="insta")
        self.assertEqual(carton.lines(data), [("S", 1.0), ("+216 · insta", 0.5)])


def _tools_ready():
    return bool(config.ffmpeg_bin()) and os.access(config.SEGMENT_BIN, os.X_OK)


@unittest.skipUnless(_tools_ready(), "ffmpeg ou rexo-segment absent")
class CardVideoTest(Base):
    def video(self, seconds=2.0, audio=True):
        out = os.path.join(self.tmp, "rendu.mp4")
        cmd = [config.ffmpeg_bin(), "-v", "error", "-y", "-f", "lavfi", "-i",
               "testsrc=s=320x180:r=25:d=%s" % seconds]
        if audio:
            cmd += ["-f", "lavfi", "-i", "sine=d=%s" % seconds, "-c:a", "aac"]
        subprocess.run(cmd + ["-c:v", "libx264", "-pix_fmt", "yuv420p", out], check=True)
        return out

    def duration(self, path):
        return carton._probe(path)["duration"]

    def test_nothing_added_without_settings(self):
        video = self.video()
        self.assertFalse(carton.append(video))
        self.assertAlmostEqual(self.duration(video), 2.0, delta=0.1)

    def test_card_follows_video_with_its_sound(self):
        parametres.save({"studio": "استوديو النور", "photographe": "Exemple"})
        parametres.set_logo(self.logo())
        video = self.video()
        self.assertTrue(carton.append(video))
        info = carton._probe(video)
        self.assertAlmostEqual(info["duration"], 2.0 - carton.CROSSFADE + carton.SECONDS, delta=0.15)
        self.assertEqual((info["width"], info["height"]), (320, 180))
        self.assertTrue(info["audio"])
        self.assertEqual([f for f in os.listdir(self.tmp) if f.startswith(".")], [])   # rien ne traine

    def test_studio_keeps_video_when_card_fails(self):
        parametres.save({"studio": "Exemple"})
        video = self.video(audio=False)
        job = mock.Mock()
        result = {}
        with mock.patch.object(carton, "make_card", side_effect=carton.CartonError("voulu")):
            studio._add_card(job, video, result)
        self.assertFalse(result["carton"])
        self.assertAlmostEqual(self.duration(video), 2.0, delta=0.1)
        self.assertIn("reste sans carton", job.add_log.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
