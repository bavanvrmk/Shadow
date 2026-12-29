"""Local speaker verification for the desktop microphone."""
from difflib import SequenceMatcher
import os
from pathlib import Path
import re
import secrets
from tempfile import NamedTemporaryFile

import numpy as np

MODEL = "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"
SHA = "98daf9bcf1c8abf3db374fec4c27a5eda7c58705bb3f180d057b085a72a88bb5"
RELEASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
PROMPTS = (
    "Shadow can you hear me clearly?",
    "Shadow please open the calculator.",
    "Shadow what classes do I have today?",
    "Shadow what time is it now?",
    "Shadow please open my calendar.",
    "Shadow read my plans for tomorrow.",
)
RATE = 16000
COUNT = 3
PROFILE_HEADER = b"SHADOW-VOICE-2\0"


def extractor(root, stopped, progress):
    import sherpa_onnx as sherpa
    from core.speech import _download
    path = root / MODEL
    if not _download(path, SHA, stopped, progress, RELEASE):
        return None
    config = sherpa.SpeakerEmbeddingExtractorConfig(model=str(path), num_threads=2)
    if not config.validate():
        raise ValueError("Speaker verification model unavailable")
    return sherpa.SpeakerEmbeddingExtractor(config)


def unit(vector):
    vector = np.asarray(vector, dtype=np.float32)
    norm = np.linalg.norm(vector)
    if not np.isfinite(norm) or norm < 1e-6:
        raise ValueError("Invalid voice profile")
    return vector / norm


class VoiceProfile:
    def __init__(self, root, model, *, recalibrate=False, stopped=None):
        self.model = model
        self.path = Path(root)/"owner.dpapi"
        self.recalibrate = recalibrate
        self.stopped = stopped
        self.phrases = [secrets.choice(PROMPTS[i::COUNT]) for i in range(COUNT)]
        self.samples = []
        self.owner = None
        self.references = None
        if not recalibrate and self.path.exists():
            import win32crypt
            _, data = win32crypt.CryptUnprotectData(self.path.read_bytes(), None, None, None, 1)
            size = model.dim * 4
            if len(data) == size:
                # Earlier versions saved just the normalized mean.
                self.owner = unit(np.frombuffer(data, dtype="<f4"))
            elif data.startswith(PROFILE_HEADER) and len(data) == len(PROFILE_HEADER) + COUNT * size:
                rows = np.frombuffer(data, dtype="<f4", offset=len(PROFILE_HEADER)).reshape(COUNT, model.dim)
                self.references = np.stack([unit(row) for row in rows])
                if np.min(self.references @ self.references.T) < .46 - 1e-6:
                    raise ValueError("Inconsistent voice profile")
                self.owner = unit(self.references.mean(axis=0))
            else:
                raise ValueError("Voice profile does not match the model")

    def prompt(self, retry=False):
        if self.owner is not None:
            return ""
        i = len(self.samples)
        hint = "Repeat the whole line in one go." if retry else "Say this like a normal command."
        return f"Voice setup · {i+1} of {COUNT}\n{hint}\n“{self.phrases[i]}”"

    def embedding(self, audio):
        stream = self.model.create_stream()
        stream.accept_waveform(RATE, audio)
        stream.input_finished()
        if not self.model.is_ready(stream):
            return None
        return unit(self.model.compute(stream))

    def enroll(self, audio, transcript):
        """Only explicit prompted utterances count. Never train on commands."""
        if self.owner is not None or not RATE <= len(audio) <= 10*RATE:
            return False
        words = lambda text: re.findall(r"[a-z]+",text.casefold())
        target = words(self.phrases[len(self.samples)])
        if SequenceMatcher(None, target, words(transcript)).ratio() < .84:
            return False
        vector = self.embedding(audio)
        if vector is None or any(vector @ prev < .46 for prev in self.samples):
            return False
        self.samples.append(vector)
        if len(self.samples) == COUNT:
            import win32crypt
            references = np.stack(self.samples)
            owner = unit(references.mean(axis=0))
            data = PROFILE_HEADER + references.astype("<f4").tobytes()
            protected = win32crypt.CryptProtectData(data,
                                                     "Shadow voice", None, None, None, 1)
            # Keep the previous profile intact through capture, encryption and
            # any cancellation while the final phrase is being processed.
            tmp = NamedTemporaryFile(dir=self.path.parent, delete=False)
            try:
                with tmp:
                    tmp.write(protected)
                if self.stopped is not None and self.stopped.is_set():
                    self.samples.pop()
                    return False
                if self.recalibrate:
                    os.replace(tmp.name, self.path)
                else:
                    # Windows rename refuses to overwrite a concurrent enrollment.
                    os.rename(tmp.name, self.path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
            self.owner = owner
            self.references = references
            self.samples.clear()
        return True

    def _verified(self, vector, threshold):
        score = float(vector @ self.owner)
        if score >= threshold:
            return True
        # Only reconsider close whole-phrase misses. One similar recording
        # alone cannot authorize a command or relax the mixed-speaker check.
        if self.references is None or threshold < .50 or score < threshold - .06:
            return False
        scores = self.references @ vector
        return bool(scores.max() >= threshold and np.count_nonzero(scores >= threshold - .10) >= 2)

    def _matches(self, audio, threshold):
        vector = self.embedding(audio)
        if vector is None:
            return False
        if self._verified(vector, threshold):
            return True
        # Never extend a clip into a nearby speaker. Synthetic silence gives
        # the model context at the edges of short, noisy utterances.
        score = float(vector @ self.owner)
        if len(audio) > 1.3*RATE:
            return False
        # A noisy single word may only qualify for a retry, never immediate
        # acceptance. Require the full three-sample profile for this path.
        noisy = score < threshold - .09
        if noisy and (threshold < .54 or self.references is None or score < .38):
            return False
        padded = self.embedding(np.pad(audio, RATE//10))
        if padded is None:
            return False
        if not noisy and self._verified(padded, threshold):
            return True
        # Try a longer margin only if both readings are close.
        if float(padded @ self.owner) < threshold - .09:
            return False
        extended = self.embedding(np.pad(audio, 2*RATE//5))
        if extended is None:
            return False
        if noisy:
            return (float(extended @ self.owner) >= threshold and
                    np.count_nonzero(self.references @ extended >= threshold - .10) >= 2)
        return self._verified(extended, threshold)

    def accepts(self, audio):
        if self.owner is None or len(audio) < RATE // 4 or not np.isfinite(audio).all():
            return False
        # Strip only near-silent edges. Keep 40 ms around consonants, and
        # never splice or remove quiet sections inside the utterance.
        active = np.flatnonzero(np.abs(audio) > .001)
        if not active.size:
            return False
        margin = RATE // 25
        audio = audio[max(0, active[0]-margin):active[-1]+margin+1]
        if len(audio) < RATE // 4:
            return False
        if not self._matches(audio, .54 if len(audio)<1.2*RATE else .50):
            return False
        if len(audio) < 1.8*RATE:
            return True
        # Cover the middle as well as both ends with disjoint samples.
        # Check the ends first to reject speaker changes early.
        count = max(2, round(len(audio) / (1.15 * RATE)))
        sections = np.array_split(audio, count)
        scores = []
        for section in (sections[0], sections[-1], *sections[1:-1]):
            vector = self.embedding(section)
            if vector is None:
                return False
            score = float(vector @ self.owner)
            if not np.isfinite(score) or score < .42:
                return False
            scores.append(score)
            if max(scores) - min(scores) > .25:
                return False
        return True
