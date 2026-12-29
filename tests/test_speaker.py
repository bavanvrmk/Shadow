"""Local voice output tests without a speaker or a model download."""
import json
import threading
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np

from core import config_manager, speaker


class VoiceOutput(TestCase):
    def tearDown(self):
        speaker.stop()

    def test_clock_and_course_code(self):
        self.assertEqual(speaker.spoken_text("CSA at 8:50 AM."), "C S A at eight fifty ay em.")
        self.assertEqual(speaker.spoken_text("9:05 pm. 11:00."), "nine oh five pee em. eleven o'clock.")
        self.assertEqual(speaker.spoken_text("9 AM, 10:30 and 2 PM."), "nine ay em, ten thirty and two pee em.")
        self.assertNotIn("shadow", speaker.spoken_text("Hey Shadow, open Paint").lower())

    def test_playback_reference_rejects_echo_but_keeps_other_speech(self):
        rng = np.random.default_rng(2026)
        with patch.object(speaker, "_last_output", 0), patch.object(speaker, "_reference", speaker.deque(maxlen=28)):
            for _ in range(10):
                speaker._reference_audio(rng.normal(size=1024),44100)
            signal = np.concatenate(tuple(speaker._reference))[-820:-308]
            self.assertTrue(speaker.playback_echo(signal*.6))
            self.assertFalse(speaker.playback_echo(rng.normal(size=512).astype(np.float32)))

    def test_phrases_preserve_content(self):
        text = "Good morning. " + "A particularly long sentence, " * 14 + "and its ending."
        chunks = list(speaker.phrases(text))
        self.assertEqual(chunks[0],"Good morning.")
        self.assertEqual(" ".join(chunks),text)
        self.assertLessEqual(max(map(len,chunks)),145)

    def test_upgrade_preserves_opt_out(self):
        with TemporaryDirectory() as temp, patch.object(config_manager,"CONFIG_DIR",temp), \
                patch.object(config_manager,"CONFIG_FILE",Path(temp)/"settings.json"):
            for old, new in (("kokoro","supertonic"),("off","off"),("windows","windows")):
                config_manager.CONFIG_FILE.write_text(json.dumps({"answer_voice":old}))
                self.assertEqual(config_manager.get_setting("answer_voice"),new)

    def test_captions_follow_audio_and_preserve_original_times(self):
        token = speaker.Playback()
        token.display = "Boss, you have a class today in room R14 at 9:30 AM."
        token.advance(0,100)
        self.assertEqual(token.caption[0].split()[0], "Boss,")
        token.advance(99,100)
        self.assertEqual(token.caption, ("at 9:30 AM.",2))

    def test_next_phrase_generated_while_first_plays(self):
        token = speaker.Playback()
        second_ready = threading.Event()
        def generate(text, speed, control):
            if text == "Second.":
                second_ready.set()
            return Mock(samples=np.ones(2000,dtype=np.float32))
        def write(samples):
            self.assertTrue(second_ready.wait(2))
            token.set()
        with patch.object(speaker,"_generate",side_effect=generate), \
                patch.object(speaker,"model",return_value=Mock(sample_rate=44100)), patch("sounddevice.OutputStream") as output:
            stream = output.return_value.__enter__.return_value
            stream.write.side_effect = write
            speaker._stream("First. Second.",1.0,token)
            stream.write.assert_called_once()
            stream.abort.assert_called_once()

    def test_new_answer_cancels_previous_and_off_is_silent(self):
        started = threading.Event()
        def play(text, token, rate):
            started.set()
            token.wait(2)
        with patch.object(config_manager,"get_setting",side_effect=["windows","off"]), \
                patch.object(speaker,"_windows",side_effect=play) as windows:
            previous = speaker.say("First.")
            self.assertTrue(started.wait(2))
            self.assertTrue(speaker.say("Second.").finished.is_set())
            self.assertTrue(previous.finished.wait(2))
            self.assertTrue(previous.is_set())
            windows.assert_called_once()
