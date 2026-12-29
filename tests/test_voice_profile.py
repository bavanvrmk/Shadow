from collections import deque
import sys
import tempfile
import threading
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np

from core.speech import Recognizer, BLOCK, AddressGate
from core.voice_profile import PROFILE_HEADER, VoiceProfile, RATE, unit


class SpeakerTests(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.model = Mock(dim=2)
        self.profile = VoiceProfile(directory.name, self.model)
        self.owner = np.array([1., 0.])
        self.other = np.array([0., 1.])
        self.audio = np.ones(3*RATE//2, dtype=np.float32)

    def test_enroll_only_consistent_prompted_samples_then_reload(self):
        p = self.profile
        self.assertFalse(p.accepts(self.audio))
        self.assertFalse(p.enroll(self.audio, "Shadow, open camera"))
        self.assertFalse(p.enroll(self.audio[:400], p.phrases[0]))
        self.model.compute.side_effect = [self.owner, self.other, self.owner, self.owner]
        self.assertTrue(p.enroll(self.audio, p.phrases[0]))
        self.assertFalse(p.enroll(self.audio, p.phrases[1]))
        self.assertEqual(len(p.samples), 1)
        crypt = Mock()
        crypt.CryptProtectData.side_effect = lambda data,*args:b"test"+data
        crypt.CryptUnprotectData.side_effect = lambda data,*args:("",data[4:])
        with patch.dict(sys.modules, win32crypt=crypt):
            self.assertTrue(p.enroll(self.audio, p.phrases[1]))
            self.assertFalse(p.path.exists())
            self.assertTrue(p.enroll(self.audio, p.phrases[2]))
            self.assertEqual(p.prompt(),"")
            self.assertFalse(p.enroll(self.audio, p.phrases[2]))
            self.assertTrue(p.path.read_bytes().startswith(b"test"))
            saved = VoiceProfile(p.path.parent,self.model)
            np.testing.assert_allclose(saved.owner, self.owner)
            np.testing.assert_allclose(saved.references, [self.owner]*3)
            p.path.write_bytes(b"testbroken")
            with self.assertRaises(ValueError):
                VoiceProfile(p.path.parent,self.model)

    def test_old_average_is_read_without_rewriting_and_invalid_references_fail_closed(self):
        path = self.profile.path
        crypt = Mock()
        crypt.CryptUnprotectData.side_effect = lambda data,*args: ("", data)
        old = self.owner.astype("<f4").tobytes()
        with patch.dict(sys.modules, win32crypt=crypt):
            path.write_bytes(old)
            saved = VoiceProfile(path.parent, self.model)
            np.testing.assert_allclose(saved.owner, self.owner)
            self.assertIsNone(saved.references)
            self.assertEqual(path.read_bytes(), old)
            for last in (b"", bytes(len(old)), self.other.astype("<f4").tobytes()):
                path.write_bytes(PROFILE_HEADER + old*2 + last)
                with self.assertRaises(ValueError):
                    VoiceProfile(path.parent, self.model)

    def test_borderline_match_needs_support_from_two_consistent_references(self):
        p = self.profile
        # Three unit references with pairwise similarity .6.
        p.references = np.zeros((3,5))
        p.references[:,0] = np.sqrt(.6)
        p.references[:,1:4] = np.eye(3) * np.sqrt(.4)
        p.owner = unit(p.references.mean(axis=0))

        def candidate(scores):
            v = np.zeros(5)
            v[0] = .4
            v[1:4] = (np.array(scores) - v[0]*np.sqrt(.6)) / np.sqrt(.4)
            v[4] = np.sqrt(1 - v @ v)
            return v

        corroborated = candidate([.54,.43,.26])
        isolated = candidate([.57,.36,.30])
        weak = candidate([.51,.41,.12])
        self.assertLess(corroborated @ p.owner, .50)
        self.assertAlmostEqual(corroborated @ p.owner, isolated @ p.owner)
        p.embedding = Mock(side_effect=[corroborated, isolated, weak, corroborated])
        self.assertTrue(p.accepts(self.audio))
        self.assertFalse(p.accepts(self.audio))
        self.assertFalse(p.accepts(self.audio))
        p.references = None
        self.assertFalse(p.accepts(self.audio))

    def test_recalibration_replaces_only_after_three_phrases_and_survives_cancellation(self):
        path = self.profile.path
        path.write_bytes(b"previous")
        stopped = threading.Event()
        crypt = Mock()
        crypt.CryptProtectData.return_value = b"updated"
        self.model.compute.return_value = self.owner
        with patch.dict(sys.modules, win32crypt=crypt):
            for outcome in ("cancel", "error", "complete"):
                stopped.clear()
                profile = VoiceProfile(path.parent, self.model, recalibrate=True, stopped=stopped)
                self.assertIsNone(profile.owner)
                for phrase in profile.phrases[:2]:
                    self.assertTrue(profile.enroll(self.audio, phrase))
                    self.assertEqual(path.read_bytes(), b"previous")
                last = profile.phrases[-1]
                if outcome == "cancel":
                    stopped.set()
                    self.assertFalse(profile.enroll(self.audio, last))
                elif outcome == "error":
                    with patch("core.voice_profile.os.replace", side_effect=PermissionError):
                        with self.assertRaises(PermissionError):
                            profile.enroll(self.audio, last)
                else:
                    self.assertTrue(profile.enroll(self.audio, last))
                self.assertEqual(path.read_bytes(), b"updated" if outcome == "complete" else b"previous")
                self.assertEqual(list(path.parent.iterdir()), [path])

    def test_reject_short_unknown_and_mixed_voices(self):
        self.profile.owner = self.owner
        self.model.compute.side_effect = [self.owner,self.other,self.owner,self.owner,self.other]
        self.assertFalse(self.profile.accepts(self.audio[:2000]))
        self.assertTrue(self.profile.accepts(self.audio))
        self.assertFalse(self.profile.accepts(self.audio))
        self.assertFalse(self.profile.accepts(np.tile(self.audio,2)))

    def test_two_second_command_checks_disjoint_speakers_even_if_average_matches(self):
        self.profile.owner = self.owner
        audio = np.repeat(np.array([.2, .7], dtype=np.float32), RATE)
        weak = np.array([.39, np.sqrt(1-.39**2)])
        self.profile.embedding = Mock(side_effect=[self.owner,self.owner,weak])
        self.assertFalse(self.profile.accepts(audio))
        _, first, last = self.profile.embedding.call_args_list
        np.testing.assert_array_equal(first.args[0], audio[:RATE])
        np.testing.assert_array_equal(last.args[0], audio[RATE:])
        self.profile.embedding = Mock(side_effect=[self.owner,weak])
        self.assertFalse(self.profile.accepts(audio))
        self.profile.embedding = Mock(side_effect=[
            self.owner, [.8,.6], [.45,np.sqrt(1-.45**2)]])
        self.assertFalse(self.profile.accepts(audio))

    def test_retry_pads_only_borderline_short_speech_and_keeps_threshold(self):
        self.profile.owner = self.owner
        short = self.audio[:RATE//2]
        def vector(score):
            return np.array([score, np.sqrt(1-score**2)])
        self.profile.embedding = Mock(side_effect=[
            vector(.47),vector(.57),
            vector(.47),vector(.52),vector(.53),
            vector(.35), vector(.49),
            vector(.48),vector(.49),vector(.56),
            vector(.48),vector(.34),
        ])
        self.assertTrue(self.profile.accepts(short))
        np.testing.assert_array_equal(self.profile.embedding.call_args.args[0],
                                      np.pad(short,RATE//10))
        self.assertFalse(self.profile.accepts(short))
        self.assertFalse(self.profile.accepts(short))
        self.assertFalse(self.profile.accepts(self.audio))
        self.assertEqual(self.profile.embedding.call_count,7)
        self.assertTrue(self.profile.accepts(short))
        np.testing.assert_array_equal(self.profile.embedding.call_args.args[0],
                                      np.pad(short, 2*RATE//5))
        self.assertFalse(self.profile.accepts(short))
        self.assertEqual(self.profile.embedding.call_count,12)

    def test_weak_short_word_needs_improving_scores_and_two_supporting_references(self):
        p = self.profile
        p.owner = self.owner
        p.references = np.stack([self.owner]*3)
        short = self.audio[:RATE//2]
        def score(s):
            return np.array([s, np.sqrt(1-s*s)])
        for scores, accepted in [
            ([.37], False), ([.41,.43], False), ([.41,.48,.53], False),
            ([.41,.48,.55], True),
        ]:
            p.embedding = Mock(side_effect=[score(s) for s in scores])
            self.assertEqual(p.accepts(short), accepted)
            self.assertEqual(p.embedding.call_count, len(scores))
        # Two references point slightly away from this voice, one toward it.
        p.references = np.stack([score(.90),[.976,-.218],[.976,-.218]])
        p.owner = unit(p.references.mean(axis=0))
        p.embedding = Mock(side_effect=[score(.41),score(.48),score(.55)])
        self.assertFalse(p.accepts(short))
        p.embedding = Mock(return_value=score(.41))
        self.assertFalse(p.accepts(self.audio))
        p.embedding.assert_called_once()

    def test_middle_speaker_cannot_hide_between_matching_ends(self):
        p = self.profile
        p.owner = self.owner
        p.embedding = Mock(side_effect=[self.owner, self.owner, self.owner, self.other])
        self.assertFalse(p.accepts(np.ones(4 * RATE, dtype=np.float32)))
        self.assertEqual(p.embedding.call_count, 4)

    def test_silence_cannot_inflate_short_command(self):
        p = self.profile
        p.owner = self.owner
        p.embedding = Mock(return_value=self.owner)
        self.assertFalse(p.accepts(np.zeros(RATE)))
        self.assertFalse(p.accepts(np.pad(np.ones(1200), 8000)))
        self.assertFalse(p.accepts(np.full(RATE, np.nan)))
        p.embedding.assert_not_called()
        self.assertTrue(p.accepts(np.pad(np.ones(8000), 4000)))
        self.assertEqual(len(p.embedding.call_args.args[0]), 8000 + 2 * RATE//25)

    def test_stranger_cannot_trigger_wake_reply_or_control(self):
        r = Recognizer.__new__(Recognizer)
        r.audio = deque([np.ones(BLOCK)]*9)
        r.position, r.last_end = 9*BLOCK, 0
        r.address = AddressGate()
        r.address.until = 12*BLOCK
        r.reply_window = lambda: "active-answer"
        r.hearing, r.reply_at_start = True, r.reply_window()
        r.detector = Mock()
        r.detector.empty.side_effect = [False, True]
        r.detector.is_speech_detected.return_value = True
        r.detector.front = Mock(start=0, samples=np.ones(10*BLOCK))
        r.profile = Mock()
        r.profile.accepts.return_value = False
        r.transcribe = Mock(return_value="Shadow stop")
        status = []
        with patch("core.speech.foreground",return_value=True):
            self.assertEqual(list(r.feed(np.ones(BLOCK), status.append)),[])
        self.assertEqual(status, ["Checking voice…", "speaker"])
        r.profile.accepts.assert_called_once()
        r.transcribe.assert_not_called()
        self.assertIsNone(r.address.until)
