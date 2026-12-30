"""Test local capture and model setup without network or microphone access."""
import hashlib
from io import BytesIO
from pathlib import Path
import threading
import tarfile
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np

from core import speech


class SpeechTests(TestCase):
    def setUp(self):
        # Do not open an installed GPU model in capture tests.
        runtime = patch("core.cohere_stt.runtime",return_value=None)
        self.runtime = runtime.start()
        self.addCleanup(runtime.stop)

    def test_nano_skips_parakeet_and_preserves_speaker_verification(self):
        from core.cohere_stt import Nano
        self.runtime.return_value = Path("local")
        stopped = threading.Event()
        with patch.object(speech,"models",return_value=Path("speech")) as models, \
                patch("core.cohere_stt.load",return_value=Mock(spec=Nano)) as load, \
                patch.object(speech,"Recognizer") as factory, patch.object(speech,"_capture"):
            progress = Mock()
            speech.listen(stopped,Mock(),progress,Mock())
            models.assert_called_once_with(stopped,progress,vad_only=True)
            factory.assert_called_once_with(Path("speech"),load.return_value)
            factory.return_value.secure_microphone.assert_called_once()

    def test_nano_transcript_uses_same_repeat_protection(self):
        from core.cohere_stt import Nano
        r = speech.Recognizer.__new__(speech.Recognizer)
        r.recognizer = Mock(spec=Nano)
        r.recognizer.decode.side_effect = ["open open open", "Shadow open Paint"]
        self.assertEqual(r.transcribe(np.ones(8000)), "Shadow open Paint")

    def test_only_addressed_commands_and_replies_pass(self):
        gate = speech.AddressGate()
        for text in ("open calculator", "they said Shadow, stop", "Shadowing", "number one", "stop"):
            self.assertEqual(gate.accept(text, 0, 100), "")
        self.assertEqual(gate.accept("Hey, Shadow! Open Paint.", 0, 100), "Open Paint.")
        self.assertEqual(gate.accept("Hello, Shadow. Am I audible?", 0, 100), "Am I audible?")
        self.assertEqual(gate.accept("Cancel", 200, 300), "")
        self.assertEqual(gate.accept("Shadow, stop.", 300, 400), "stop.")

    def test_split_address_is_short_lived_and_single_use(self):
        gate = speech.AddressGate()
        self.assertEqual(gate.accept("Shadow.", 0, 100), "")
        self.assertEqual(gate.accept("Number one.", 8000, 32000), "Number one.")
        self.assertEqual(gate.accept("Number two.", 32100, 33000), "")
        gate.accept("Hey Shadow!", 34000, 35000)
        self.assertEqual(gate.accept("Open Paint", 83000, 93000), "Open Paint")
        gate.accept("Shadow", 94000, 95000)
        self.assertEqual(gate.accept("Open Paint", 159000, 165000), "")

    def test_implicit_reply_must_rise_above_background(self):
        rng = np.random.default_rng(104)
        room = rng.normal(0,.02,speech.RATE*2).astype(np.float32)
        nearby = room[:speech.BLOCK*10]
        self.assertTrue(speech.foreground(nearby))
        self.assertFalse(speech.clear_reply(nearby, room))
        self.assertTrue(speech.clear_reply(nearby * 4, room))
        self.assertTrue(speech.clear_reply(nearby, room[:0]))

    def test_quiet_speech_and_single_peaks_do_not_pass(self):
        audio = np.full(speech.BLOCK*6, .005, dtype=np.float32)
        audio[0] = .95
        self.assertFalse(speech.foreground(audio))
        audio[speech.BLOCK:] = .04
        self.assertTrue(speech.foreground(audio))

    def test_soft_speech_requires_a_quiet_room_and_sustained_signal(self):
        rng = np.random.default_rng(200)
        room = rng.normal(0,.0006, speech.RATE)
        voice = rng.normal(0,.007, speech.BLOCK*12)
        self.assertFalse(speech.foreground(voice))
        self.assertTrue(speech.clear_reply(voice,room,quiet=True))
        self.assertFalse(speech.clear_reply(voice,room*7,quiet=True))
        self.assertFalse(speech.clear_reply(voice,room[:100],quiet=True))
        self.assertFalse(speech.clear_reply(voice[:2*speech.BLOCK],room,quiet=True))

    def test_wake_word_retry_needs_exact_address_and_unchanged_command(self):
        r = speech.Recognizer.__new__(speech.Recognizer)
        r.address = speech.AddressGate()
        r.transcribe = Mock(side_effect=["Shadow, can you hear me?", "Show can you hear me?",
                                         "Shadow, open the browser."])
        samples = np.pad(np.ones(8000, dtype=np.float32), 1200)
        raw = "Show can you hear me?"
        result = r.retry_address(raw,samples)
        self.assertEqual(r.address.accept(result, 0, 1), "can you hear me?")
        self.assertEqual(len(r.transcribe.call_args.args[0]), 8000)
        for _ in range(2):
            self.assertEqual(r.retry_address(raw,samples),raw)
            self.assertEqual(r.address.accept(raw, 0, 1),"")

    def test_quiet_segment_uses_original_for_verification_and_onset_window_for_reply(self):
        from collections import deque
        r = speech.Recognizer.__new__(speech.Recognizer)
        room = np.full(speech.BLOCK,.0005,dtype=np.float32)
        voice = np.full(speech.BLOCK,.008,dtype=np.float32)
        r.audio = deque([room]*30+[voice]*10)
        r.position, r.last_end = 40*speech.BLOCK, 0
        r.hearing = False
        r.address = speech.AddressGate()
        r.reply_window = Mock(return_value="original")
        r.detector = Mock()
        r.detector.is_speech_detected.return_value = True
        r.detector.empty.side_effect = [True,False,True]
        r.detector.front = Mock(start=30*speech.BLOCK, samples=np.ones(12*speech.BLOCK))
        r.profile = Mock()
        r.profile.accepts.return_value = True
        r.transcribe = Mock(return_value="Why?")
        self.assertEqual(list(r.feed(voice,Mock())),[])
        np.testing.assert_allclose(r.detector.accept_waveform.call_args.args[0],voice*4)
        r.reply_window.return_value = "new"
        self.assertEqual(list(r.feed(voice,Mock())),[])
        np.testing.assert_allclose(r.profile.accepts.call_args.args[0],.008)
        r.transcribe.assert_called_once()

    def test_a_quick_soft_reply_is_compared_to_the_gap_after_previous_speech(self):
        from collections import deque
        r = speech.Recognizer.__new__(speech.Recognizer)
        block = np.ones(speech.BLOCK, dtype=np.float32)
        r.audio = deque([block*.1]*48 + [block*.0005]*10 + [block*.008]*10)
        r.position, r.last_end = 68*speech.BLOCK, 48*speech.BLOCK
        r.hearing = False
        r.address = speech.AddressGate()
        r.reply_window = lambda: "question"
        r.detector = Mock()
        r.detector.is_speech_detected.return_value = False
        r.detector.empty.side_effect = [False,True]
        r.detector.front = Mock(start=58*speech.BLOCK, samples=np.ones(10*speech.BLOCK))
        r.profile = Mock()
        r.profile.accepts.return_value = True
        r.transcribe = Mock(return_value="Cancel")
        self.assertEqual(list(r.feed(block*0,Mock())), [("question","Cancel")])
        r.profile.accepts.assert_called_once()

    def test_repeated_decode_is_retried_without_dispatching_duplicates(self):
        recognizer = speech.Recognizer.__new__(speech.Recognizer)
        recognizer.recognizer = Mock()
        stream = recognizer.recognizer.create_stream
        stream.side_effect = [Mock(result=Mock(text=text)) for text in (
            "stop stop stop", "open open open", "Open Calculator.", "a a a", "b b b")]
        samples = np.ones(24000, dtype=np.float32)
        self.assertEqual(recognizer.transcribe(samples), "stop")
        self.assertEqual(recognizer.transcribe(samples), "Open Calculator.")
        self.assertEqual(recognizer.transcribe(samples), "")
        self.assertEqual(recognizer.transcribe(np.zeros_like(samples)), "")

    def test_empty_decode_retries_trimmed_phrase(self):
        recognizer = speech.Recognizer.__new__(speech.Recognizer)
        recognizer.recognizer = Mock()
        stream = recognizer.recognizer.create_stream
        stream.side_effect = [Mock(result=Mock(text="")), Mock(result=Mock(text="Shadow, hello."))]
        self.assertEqual(recognizer.transcribe(np.pad(np.ones(8000),1600)), "Shadow, hello.")
        self.assertEqual(stream.call_count, 2)

    def test_stalled_microphone_reopens_without_reusing_armed_audio(self):
        from contextlib import nullcontext
        import queue
        stopped = threading.Event()
        original, fresh = Mock(), Mock()
        original.profile.prompt.return_value = ""
        fresh.feed.return_value = ["Am I audible?"]
        stalled, live = Mock(), queue.Queue()
        stalled.get.side_effect = queue.Empty
        live.put((False, np.zeros(speech.BLOCK)))
        progress = Mock()
        heard = Mock(side_effect=lambda _:stopped.set())
        with (patch("sounddevice.InputStream", side_effect=lambda **kw:nullcontext(Mock(active=True))) as mic,
              patch.object(speech,"models"), patch.object(speech,"Recognizer",side_effect=[original,fresh]),
              patch("core.speech.queue.Queue",side_effect=[stalled,live])):
            speech.listen(stopped, Mock(), progress, heard)
        self.assertEqual(mic.call_count,2)
        progress.assert_any_call("Reconnecting microphone…")
        self.assertIs(fresh.profile,original.profile)
        original.feed.assert_not_called()
        heard.assert_called_once_with("Am I audible?")

    def test_cached_model_verified_and_partial_download_discarded(self):
        digest = hashlib.sha256(b"verified").hexdigest()
        bad, good = BytesIO(b"partial"), BytesIO(b"verified")
        bad.status = good.status = 200
        with TemporaryDirectory() as folder, patch.object(speech, "urlopen", side_effect=[bad, good]) as get:
            stopped = threading.Event()
            path = Path(folder)/"model"
            with self.assertRaises(ValueError):
                speech._download(path, digest, stopped, Mock())
            self.assertEqual(list(Path(folder).iterdir()), [])
            self.assertTrue(speech._download(path, digest, stopped, Mock()))
            self.assertTrue(speech._download(path, digest, stopped, Mock()))
            self.assertEqual(get.call_count, 2)

    def test_resume_download_at_verified_offset(self):
        response = BytesIO(b"fied")
        response.status = 206
        response.headers = {"Content-Range":"bytes 4-7/8"}
        with TemporaryDirectory() as folder, patch.object(speech, "urlopen",return_value=response) as get:
            path = Path(folder)/"model"
            (Path(folder)/"model.part").write_bytes(b"veri")
            speech._download(path, hashlib.sha256(b"verified").hexdigest(), threading.Event(), Mock())
            self.assertEqual(get.call_args.args[0].get_header("Range"),"bytes=4-")
            self.assertEqual(path.read_bytes(), b"verified")

    def test_truncated_or_dropped_download_keeps_part_and_resumes(self):
        digest = hashlib.sha256(b"verified").hexdigest()
        first = BytesIO(b"veri")
        first.status = 200
        first.headers = {"Content-Length": "8"}

        class DroppedStream:
            status = 206
            headers = {"Content-Range": "bytes 4-7/8"}
            def __init__(self):
                self.calls = 0
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self, size):
                self.calls += 1
                if self.calls == 1:
                    return b"fi"
                raise TimeoutError("stalled")

        final = BytesIO(b"ed")
        final.status = 206
        final.headers = {"Content-Range": "bytes 6-7/8"}

        with TemporaryDirectory() as folder, patch.object(speech, "urlopen", side_effect=[first, DroppedStream(), final]) as get:
            stopped = threading.Event()
            with patch.object(stopped, "wait", return_value=False):
                path = Path(folder) / "model"
                self.assertTrue(speech._download(path, digest, stopped, Mock()))
            self.assertEqual(path.read_bytes(), b"verified")
            self.assertEqual(get.call_count, 3)
            self.assertEqual(get.call_args_list[1].args[0].get_header("Range"), "bytes=4-")
            self.assertEqual(get.call_args_list[2].args[0].get_header("Range"), "bytes=6-")

    def test_installer_only_unpacks_known_files(self):
        digest = hashlib.sha256(b"test").hexdigest()
        with TemporaryDirectory() as folder, patch.dict("os.environ", LOCALAPPDATA=folder), \
                patch.object(speech,"FILES",{"tokens.txt":digest}), patch.object(speech,"VAD_SHA",digest), \
                patch.object(speech,"urlopen",side_effect=AssertionError("unexpected download")):
            root = Path(folder)/"Shadow"/"speech"
            root.mkdir(parents=True)
            (root/"silero_vad.onnx").write_bytes(b"test")
            archive = root/(speech.MODEL+".tar.bz2")
            with tarfile.open(archive, "w:bz2") as bundle:
                for member in ("tokens.txt","../unexpected"):
                    entry = tarfile.TarInfo(speech.MODEL+"/"+member)
                    entry.size = 4
                    bundle.addfile(entry,BytesIO(b"test"))
            with patch.object(speech,"ARCHIVE_SHA",hashlib.sha256(archive.read_bytes()).hexdigest()):
                self.assertEqual(speech.models(threading.Event(),Mock()),root)
                self.assertFalse(archive.exists())
                self.assertFalse((root/"unexpected").exists())
                self.assertEqual((root/speech.MODEL/"tokens.txt").read_bytes(),b"test")
                self.assertEqual(speech.models(threading.Event(),Mock()),root)

    def test_overflow_resets_audio_but_keeps_listener_and_model(self):
        from contextlib import nullcontext
        stopped = threading.Event()
        original, fresh = Mock(), Mock()
        fresh.feed.return_value = ["Open Paint"]
        def open_stream(**kwargs):
            kwargs["callback"](np.zeros((512, 1)), 512, None, Mock(input_overflow=True))
            return nullcontext(Mock(active=True))

        with patch("sounddevice.InputStream", side_effect=open_stream), patch.object(speech, "models"), \
                patch.object(speech, "Recognizer", side_effect=[original, fresh]) as factory:
            speech.listen(stopped, Mock(), Mock(), lambda _: stopped.set())
        original.feed.assert_not_called()
        factory.assert_called_with(original.root, original.recognizer)
        fresh.feed.assert_called_once()

    def test_anyone_mode_uses_transcription_without_loading_a_profile(self):
        from contextlib import nullcontext
        stopped = threading.Event()
        recognizer = Mock(profile=None)
        recognizer.feed.return_value = ["What time is it?"]
        def open_stream(**kwargs):
            kwargs["callback"](np.zeros((512, 1)),512,None,Mock(input_overflow=False))
            return nullcontext(Mock(active=True))
        heard = Mock(side_effect=lambda text: stopped.set())
        with patch("sounddevice.InputStream",side_effect=open_stream), patch.object(speech,"models"), \
                patch.object(speech,"Recognizer",return_value=recognizer):
            speech.listen(stopped,Mock(),Mock(),heard,verify_speaker=False)
        recognizer.secure_microphone.assert_not_called()
        heard.assert_called_once_with("What time is it?")

    def test_capture_stops_without_dispatching_late_audio(self):
        stopped = threading.Event()
        events = []
        def open_stream(**kwargs):
            stream = Mock()
            stream.active = True
            kwargs["callback"](np.zeros((512, 1)), 512, None, Mock(input_overflow=False))
            from contextlib import nullcontext
            return nullcontext(stream)

        def heard(text):
            events.append(text)
            stopped.set()

        with patch("sounddevice.InputStream", side_effect=open_stream), \
                patch.object(speech, "models"), patch.object(speech, "Recognizer") as recognizer:
            recognizer.return_value.feed.return_value = ["Stop.", "Open Paint."]
            speech.listen(stopped, lambda: events.append("ready"), Mock(), heard)
        self.assertEqual(events, ["ready", "Stop."])
