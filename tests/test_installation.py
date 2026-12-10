"""Installateur : manifeste des composants, telechargement repris et verifie, etats."""
import hashlib
import http.client
import http.server
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from montagia import installation  # noqa: E402

PAYLOAD = bytes(range(256)) * 4096           # 1 Mo


class RangeHandler(http.server.BaseHTTPRequestHandler):
    """Serveur de fichiers minimal qui accepte la reprise (Range), comme Hugging Face."""
    files = {}
    cut_after = None                          # coupe la premiere reponse apres n octets

    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        data = self.files.get(self.path)
        if data is None:
            self.send_error(404)
            return
        start = 0
        match = re.match(r"bytes=(\d+)-", self.headers.get("Range") or "")
        if match:
            start = int(match.group(1))
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, len(data) - 1, len(data)))
        else:
            self.send_response(200)
        body = data[start:]
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if RangeHandler.cut_after is not None:
            limit, RangeHandler.cut_after = RangeHandler.cut_after, None
            self.wfile.write(body[:limit])
            self.wfile.flush()
            self.connection.shutdown(2)       # connexion coupee en plein telechargement
            return
        self.wfile.write(body)


class ManifestCase(unittest.TestCase):
    def test_manifest_is_complete_and_coherent(self):
        m = installation.load_manifest()
        ids = [c["id"] for c in m["composants"]]
        self.assertEqual(len(ids), len(set(ids)))
        for i, c in enumerate(m["composants"]):
            self.assertIn(c["niveau"], installation.LEVELS + ("option",), c["id"])
            self.assertTrue(c["licence"]["lien"].startswith("https://"), c["id"])
            self.assertGreater(c["taille"], 0)
            for dep in c.get("requiert", []):
                self.assertIn(dep, ids[:i], "%s doit venir apres %s" % (c["id"], dep))
            for f in c.get("fichiers", []):
                self.assertTrue(f["url"].startswith("https://"), f["url"])
                self.assertRegex(f["sha256"], r"^[0-9a-f]{64}$")
            if c["type"] == "app_dmg":
                self.assertEqual(c["app"]["equipe"], "DJ6XS33FX8")
        self.assertTrue(any(c.get("accord") for c in m["composants"] if c["id"] == "assistant"))

    def test_levels_include_lower_levels_and_chosen_options(self):
        m = installation.load_manifest()
        essential = installation.plan(m, "essentiel")
        studio = installation.plan(m, "studio")
        self.assertEqual(essential, ["ffmpeg", "whisper"])
        self.assertTrue(set(essential) < set(studio))
        self.assertIn("effectcraft", studio)
        self.assertNotIn("assistant", installation.plan(m, "complet"))
        self.assertIn("assistant", installation.plan(m, "essentiel", extras=("assistant",)))

    def test_versions_compare_as_numbers(self):
        self.assertLess(installation.version_tuple("0.9.1"), installation.version_tuple("0.20.1"))
        self.assertGreaterEqual(installation.version_tuple("0.24.1"), installation.version_tuple("0.24.1"))


class DownloadCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rexo-installation-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        RangeHandler.files = {"/modele.bin": PAYLOAD}
        RangeHandler.cut_after = None
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        for name, value in (("ROOT", self.tmp), ("DOWNLOADS", os.path.join(self.tmp, "cache"))):
            p = mock.patch.object(installation, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(installation, "_pause")
        p.start()
        self.addCleanup(p.stop)
        self.manifest = {"format": "rexo-composants", "composants": []}

    def installer(self, comps):
        self.manifest["composants"] = comps
        return installation.Installer(self.manifest)

    def wait(self, inst, cid):
        for _ in range(500):
            task = inst.tasks.get(cid)
            if task and task.phase in ("termine", "erreur"):
                return task
            time.sleep(0.01)
        self.fail("installation trop longue")
        return None

    def comp(self, sha=None, dest="models/modele.bin"):
        return {"id": "m", "titre": "Modèle", "niveau": "essentiel", "type": "fichiers", "taille": len(PAYLOAD),
                "licence": {"nom": "x", "lien": "https://x"},
                "fichiers": [{"url": self.url + "/modele.bin", "dest": dest, "taille": len(PAYLOAD),
                              "sha256": sha or hashlib.sha256(PAYLOAD).hexdigest()}]}

    def test_cut_download_resumes_and_is_verified(self):
        RangeHandler.cut_after = 300000
        inst = self.installer([self.comp()])
        inst.enqueue(["m"])
        task = self.wait(inst, "m")
        self.assertEqual(task.phase, "termine", task.error)
        with open(os.path.join(self.tmp, "models", "modele.bin"), "rb") as fh:
            self.assertEqual(fh.read(), PAYLOAD)
        self.assertEqual(installation.component_state(self.manifest["composants"][0])["etat"], "installe")

    def test_wrong_checksum_is_refused_and_nothing_installed(self):
        inst = self.installer([self.comp(sha="0" * 64)])
        inst.enqueue(["m"])
        task = self.wait(inst, "m")
        self.assertEqual(task.phase, "erreur")
        self.assertIn("empreinte", task.error)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "models", "modele.bin")))

    def test_license_agreement_is_required(self):
        comp = dict(self.comp(), accord="J'accepte")
        inst = self.installer([comp])
        with self.assertRaises(installation.InstallError):
            inst.enqueue(["m"])
        self.assertEqual(inst.enqueue(["m"], accepted=["m"]), ["m"])
        self.assertEqual(self.wait(inst, "m").phase, "termine")

    def test_binary_from_zip_is_checked_after_extraction(self):
        binary = b"#!/bin/sh\necho ffmpeg\n"
        buf = os.path.join(self.tmp, "ffmpeg.zip")
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("ffmpeg", binary)
        with open(buf, "rb") as fh:
            RangeHandler.files["/ffmpeg.zip"] = fh.read()
        comp = {"id": "ffmpeg", "titre": "ffmpeg", "niveau": "essentiel", "type": "binaires_zip", "taille": 10,
                "licence": {"nom": "x", "lien": "https://x"},
                "fichiers": [{"url": self.url + "/ffmpeg.zip", "membre": "ffmpeg", "dest": "bin/ffmpeg",
                              "sha256": hashlib.sha256(binary).hexdigest()}]}
        inst = self.installer([comp])
        inst.enqueue(["ffmpeg"])
        self.assertEqual(self.wait(inst, "ffmpeg").phase, "termine")
        dest = os.path.join(self.tmp, "bin", "ffmpeg")
        self.assertTrue(os.access(dest, os.X_OK))
        self.assertEqual(installation.component_state(comp)["etat"], "installe")


class StateCase(unittest.TestCase):
    APP = {"id": "filmcraft", "type": "app_dmg",
           "app": {"nom": "FilmCraft", "bundle": "ai.storyteller.filmcraft", "version_min": "0.20.1", "equipe": "DJ6XS33FX8"}}

    def test_craft_app_state_checks_version_and_publisher(self):
        cases = [({}, "manquant"),
                 ({"path": "/A", "version": "0.19.0", "equipe": "DJ6XS33FX8"}, "ancien"),
                 ({"path": "/A", "version": "0.21.0", "equipe": "AUTRE12345"}, "ancien"),
                 ({"path": "/A", "version": "0.21.0", "equipe": "DJ6XS33FX8"}, "installe")]
        for info, expected in cases:
            with mock.patch.object(installation, "app_info", return_value=info):
                self.assertEqual(installation.component_state(self.APP)["etat"], expected, info)

    def test_effectcraft_model_waits_for_effectcraft(self):
        comp = {"id": "sam2", "type": "modele_effectcraft", "requiert": ["effectcraft"],
                "fichiers": [{"dest": "/nulle/part/sam.safetensors", "taille": 10}]}
        self.assertEqual(installation.component_state(comp, {"effectcraft": {"etat": "manquant"}})["etat"], "attente")
        self.assertEqual(installation.component_state(comp, {"effectcraft": {"etat": "installe"}})["etat"], "manquant")

    def test_effects_env_needs_embedkit_at_the_pinned_version(self):
        self.assertRegex(installation.embedkit_version(), r"^\d+\.\d+\.\d+$")
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        python = os.path.join(root, "venv", "bin", "python")
        os.makedirs(os.path.dirname(python))
        with open(python, "w") as fh:
            fh.write("#!/bin/sh\n")
        os.chmod(python, 0o755)
        store = os.path.join(root, "modeles")
        for m in installation.EFFECT_MODELS:
            os.makedirs(os.path.join(store, m))
        site = os.path.join(root, "venv", "lib", "python3.11", "site-packages")
        os.makedirs(site)
        with mock.patch.object(installation.config, "EFFECTS_PYTHON", python), \
                mock.patch.object(installation, "embedkit_store", return_value=store):
            # environnement installe avant le depot separe : embedkit absent, a completer
            self.assertEqual(installation.component_state({"type": "effets"})["etat"], "manquant")
            os.makedirs(os.path.join(site, "embedkit-0.0.1.dist-info"))
            self.assertEqual(installation.component_state({"type": "effets"})["etat"], "manquant")
            os.makedirs(os.path.join(site, "embedkit-%s.dist-info" % installation.embedkit_version()))
            self.assertEqual(installation.component_state({"type": "effets"})["etat"], "installe")

    def test_system_scan_flags_apple_chip_and_old_macos(self):
        manifest = {"plateformes": ["macos-x86_64"], "macos_minimum": "12.0"}
        with mock.patch.object(installation.platform, "mac_ver", return_value=("11.7", "", "")), \
                mock.patch.object(installation.platform, "machine", return_value="arm64"):
            scan = installation.scan_system(manifest)
        self.assertFalse(scan["compatible"])
        self.assertEqual(len(scan["problemes"]), 2)
        with mock.patch.object(installation.platform, "mac_ver", return_value=("12.7.6", "", "")), \
                mock.patch.object(installation.platform, "machine", return_value="x86_64"):
            self.assertTrue(installation.scan_system(manifest)["compatible"])


class TidyCase(unittest.TestCase):
    """Fin de l'installation : il ne reste que l'icone (archive et dossier a la Corbeille)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rexo-tidy-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        home = os.path.join(self.tmp, "home")
        os.makedirs(os.path.join(home, ".Trash"))
        p = mock.patch.dict(os.environ, {"HOME": home})
        p.start()
        self.addCleanup(p.stop)
        self.downloads = os.path.join(home, "Downloads")
        self.source = os.path.join(self.downloads, "Rexo Studio")
        os.makedirs(os.path.join(self.source, "app"))
        for rel in ("Installer Rexo Studio.command", "app/VERSION"):
            with open(os.path.join(self.source, rel), "w") as fh:
                fh.write("1.0.2")
        for name in ("RexoStudio-1.0.2-macOS.zip", "RexoStudio-1.0.2-macOS (1).zip", "photos.zip"):
            with open(os.path.join(self.downloads, name), "w") as fh:
                fh.write("x")

    def test_downloaded_archive_and_folder_go_to_trash(self):
        self.assertIn("Corbeille", installation.tidy_downloads(self.source))
        self.assertEqual(os.listdir(self.downloads), ["photos.zip"])          # rien d'autre n'est touche
        self.assertEqual(len(os.listdir(os.path.join(os.environ["HOME"], ".Trash"))), 3)

    def test_foreign_folder_is_left_alone(self):
        os.remove(os.path.join(self.source, "app", "VERSION"))
        self.assertEqual(installation.tidy_downloads(self.source), "rien à ranger")
        self.assertEqual(installation.tidy_downloads(""), "rien à ranger")
        self.assertEqual(len(os.listdir(self.downloads)), 4)


class PageCase(unittest.TestCase):
    def test_page_server_refuses_foreign_requests(self):
        installation.Handler.manifest = installation.load_manifest()
        installation.Handler.installer = mock.Mock(snapshot=lambda: {"taches": []})
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), installation.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]

        def call(method, path, headers=None, body=None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            data = resp.read()
            conn.close()
            return resp.status, data

        self.assertEqual(call("GET", "/api/etat")[0], 200)
        self.assertEqual(call("GET", "/api/etat", {"Host": "evil.example:%d" % port})[0], 403)
        self.assertEqual(call("POST", "/api/quitter", {"Content-Type": "text/plain"}, b"{}")[0], 403)
        status, page = call("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Installation de Rexo Studio", page)
        status, data = call("GET", "/api/scan")
        self.assertEqual(status, 200)
        self.assertIn("composants", json.loads(data))


if __name__ == "__main__":
    unittest.main()
