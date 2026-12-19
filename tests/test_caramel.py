"""Caramel boundaries. The audio check uses verified local weights when present."""
import io
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from service.app import app
from service.core.cache import cache_key
from service.core.chunking import chunk_text
from service.core.config import config
from service.core.model_catalog import CARAMEL_SUPPORTED, CARAMEL_VOICES, catalog
from service.core.setup import has_local_voice
from service.providers.caramel import spoken_text


VOICE = "caramel-2-female"


class CaramelTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_pack_is_optional_and_selection_never_downloads_weights(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "models_dir", Path(tmp)):
            inventory = catalog()
            voices = self.client.get("/voices").json()["voices"]
            caramel = [v for v in voices if v["id"] in CARAMEL_VOICES]
            self.assertTrue(all("tones" not in v for v in voices if v not in caramel))
            self.assertFalse(any(voice["available"] for voice in caramel))
            self.assertFalse(any(asset.startswith("caramel-") for group in inventory["languages"]
                                 for asset in group["assets"]))
            if CARAMEL_SUPPORTED:
                pack, = inventory["packs"]
                self.assertEqual(pack["id"], "caramel-2")
                self.assertEqual({v["id"] for v in caramel}, set(CARAMEL_VOICES))
                for voice in caramel:
                    self.assertEqual(voice["sample_rate"], 48000)
                    self.assertIn("thinking", voice["tones"])
                self.assertEqual(len(pack["assets"]), 5)
                self.assertEqual(pack["voices"][0]["assets"], pack["voices"][1]["assets"])
            else:
                self.assertEqual(inventory["packs"], [])
                self.assertEqual(caramel, [])
            for endpoint in ("/synthesize", "/stream", "/export"):
                response = self.client.post(endpoint, json={"voice": VOICE, "text": "Hello."})
                self.assertEqual(response.status_code, 503 if CARAMEL_SUPPORTED else 422)
                if CARAMEL_SUPPORTED:
                    self.assertEqual(response.json()["error"], "setup_needed")
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_invalid_settings_and_live_file_access_are_rejected(self):
        for body in ({"voice": VOICE, "tone": "unknown"}, {"voice": VOICE, "rate": 0},
                     {"voice": "caramel-2-unknown"},
                     {"voice": "af_bella", "tone": "thinking"}, {"session_id": "../session"},
                     {"session_id": "x" * 256}):
            response = self.client.post("/stream", json={"text": "Hello.", **body})
            self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.post("/export", json={"job_id": "x" * 256}).status_code, 422)
        self.assertEqual(self.client.get("/audio/test/live.part").status_code, 404)
        self.assertEqual(self.client.get("/audio/missing/live.mp3").status_code, 404)

    def test_short_utterances_keep_text_and_respect_smaller_user_limit(self):
        text = "Hello! Is it time?\n\n" + "Today " * 60 + "x" * 300
        chunks = chunk_text(text, voice=VOICE, max_chars=85)
        self.assertEqual(chunks[:2], ["Hello!", "Is it time?"])
        self.assertTrue(all(0 < len(c) <= 85 for c in chunks))
        self.assertEqual("".join("".join(chunks).split()), "".join(text.split()))
        self.assertEqual(chunk_text("Hello! Is it time?", voice="af_bella"), ["Hello! Is it time?"])

    def test_spoken_identifiers_preserve_digits_and_dates(self):
        self.assertEqual(spoken_text("Port 5517, code 0359, MP3 in 2026."),
                         "Port five five one seven, code zero three five nine, M P three in twenty twenty six.")
        self.assertEqual(spoken_text("Pay 19.95 for 2 books."), "Pay 19.95 for 2 books.")

    def test_cache_distinguishes_tones(self):
        args = ("Hello.", VOICE, 1.0, "pcm")
        self.assertEqual(cache_key(*args), cache_key(*args, "normal"))
        self.assertNotEqual(cache_key(*args, "happy"), cache_key(*args, "serious"))

    @unittest.skipUnless(CARAMEL_SUPPORTED and has_local_voice("caramel"),
                         "Requires a verified Caramel-2 pack in LV_MODELS_DIR and Apple Silicon")
    def test_real_audio_stream_replay_export_and_speed(self):
        with tempfile.TemporaryDirectory() as tmp, patch.multiple(
            config, cache_dir=Path(tmp) / "cache", output_dir=Path(tmp) / "output"
        ):
            body = {"voice": VOICE, "tone": "happy", "text": "Hello there! How are you today?"}
            result = self.client.post("/stream", json={**body, "live": True})
            self.assertEqual(result.status_code, 200, result.text)
            job = result.json()
            audio = self.client.get(job["live_url"])
            self.assertEqual(audio.headers["content-type"], "audio/mpeg")
            self.assertGreater(len(audio.content), 2048)
            self.assertEqual(audio.content, self.client.get(job["chunks"][0]["url"]).content)
            for source in ({"job_id": job["job_id"]}, body):
                self.assertEqual(audio.content, self.client.post("/export", json=source).content)
            lengths = []
            for rate in (1, 1.5):
                response = self.client.post("/synthesize", json={**body, "format": "wav", "rate": rate})
                with wave.open(io.BytesIO(response.content)) as wav:
                    self.assertEqual((wav.getframerate(), wav.getnchannels()), (48000, 1))
                    lengths.append(wav.getnframes())
            self.assertAlmostEqual(lengths[0] / lengths[1], 1.5, delta=0.05)
