import base64
import io
import unittest
import wave

from server import coach
from server.call import Sounds


class TalkTest(unittest.TestCase):
    def test_isolated_history(self):
        sounds = Sounds(":memory:")
        self.addCleanup(sounds.db.close)
        result = dict(phrase="accent", heard="like bed", target="like cat", cue="Open wider.")
        sounds.record("en-US", result)
        sounds.record("en-US", result)
        item, = sounds.history("en-US")
        self.assertEqual(item["occurrences"], 2)
        with self.assertRaises(ValueError):
            sounds.focus("es", item["id"], True)
        sounds.focus("en-US", item["id"], True)
        sounds.focus("en-US", item["id"], True)
        self.assertEqual(sounds.history("es"), [])
        self.assertEqual(sounds.history("en-US")[0]["focus"], 1)

    def test_pcm(self):
        data = bytes(range(256)) * 125
        audio = coach.audio_input(data)
        with wave.open(io.BytesIO(base64.b64decode(audio["url"].split(",")[1]))) as wav:
            self.assertEqual((wav.getframerate(), wav.getnchannels(), wav.getsampwidth()), (16000, 1, 2))
            self.assertEqual(wav.readframes(wav.getnframes()), data)
        for size in (0, 3198, 3201, 640002):
            with self.assertRaises(ValueError):
                coach.audio_input(bytes(size))

    def test_trill_control(self):
        contrast = dict(rhotic=True, phrase="Mi perro se llama Paco", heard="pero", target="perro", cue="Haz vibrar la lengua.")
        self.assertFalse(coach.supported("es", contrast))
        self.assertTrue(coach.supported("es", dict(rhotic=False, phrase="peso", heard="piso", target="peso", cue="Abre la boca.")))
