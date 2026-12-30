"""Local English command recognition. Audio only lives in the listening session."""
import hashlib
from collections import deque
import http.client
import os
from pathlib import Path
import queue
import re
import tarfile
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


RELEASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
MODEL = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
ARCHIVE_SHA = "32138e576b4f074155bb3c51f3a7c242c741948b5fce2c6e670cfbf43ccd4775"
VAD_SHA = "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6"
FILES = {
    "decoder.int8.onnx": "4d097bae3bac5c96018d5293ba39f1b657296102b142affda40378f38b020f41",
    "encoder.int8.onnx": "742e2e690c0e3c4196a7563c78152828e6c11a8c91f8c9152844ea8541355837",
    "encoder.int8.weights": "b6678f0e972a038eb45f0f891c3a6be4a810131570e1d4b4702112a7b5aacfbb",
    "joiner.int8.onnx": "77a29f3e5ac7d37074e0af465391b80f314015d5b97f0f90c6c7767f1d56f428",
    "tokens.txt": "ec182b70dd42113aff6c5372c75cac58c952443eb22322f57bbd7f53977d497d",
}
RATE = 16000
BLOCK = 512
WAKE_SECONDS = 3.5
HINTS = {
    "quiet": "Too quiet · move closer to the mic",
    "short": "Too short · say the full command",
    "speaker": "Voice not matched · try recalibrating",
    "unclear": "Words unclear · please repeat",
    "wake": "Start with “Shadow”",
    "gap": "Audio dropped · please repeat",
    "noise": "Background noise · speak closer",
}


def _valid(path, expected):
    if not path.is_file():
        return False
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest() == expected


def _expected_total(response, offset):
    headers = getattr(response, "headers", None) or {}
    if response.status == 206:
        content_range = headers.get("Content-Range", "")
        if "/" in content_range:
            total = content_range.rsplit("/", 1)[1].strip()
            if total.isdigit():
                return int(total)
    length = headers.get("Content-Length")
    if length is not None and str(length).strip().isdigit():
        return offset + int(str(length).strip())
    return None


def _download_label(offset, total=None):
    done = offset // 1048576
    if total and total >= 1048576:
        return f"Downloading speech model · {done} / {total // 1048576} MB"
    return f"Downloading speech model · {done} MB"


def _download(path, expected, stopped, progress, release=RELEASE):
    if _valid(path, expected):
        return True
    partial = path.with_suffix(path.suffix + ".part")
    expected_total = None
    stalled = 0
    for attempt in range(32):
        if stopped.is_set():
            return False
        offset = partial.stat().st_size if partial.exists() else 0
        if offset and _valid(partial, expected):
            partial.replace(path)
            return True
        if expected_total is not None and offset > expected_total:
            partial.unlink(missing_ok=True)
            offset = 0
        request = Request(release + path.name)
        if offset:
            request.add_header("Range", f"bytes={offset}-")
        progress(_download_label(offset, expected_total) if offset else "Downloading speech model…")
        start_offset = offset
        try:
            response = urlopen(request, timeout=30)
        except HTTPError as exc:
            code = exc.code
            exc.close()
            if code == 416 and offset:
                partial.unlink(missing_ok=True)
                continue
            if code in (429, 500, 502, 503, 504) and stalled < 8:
                stalled += 1
                if stopped.wait(min(5, stalled)):
                    return False
                continue
            raise
        except (URLError, OSError, http.client.HTTPException):
            stalled += 1
            if stalled >= 8:
                raise
            if stopped.wait(min(5, stalled)):
                return False
            continue
        try:
            with response:
                if response.status != 206:
                    offset = 0
                    start_offset = 0
                elif not response.headers.get("Content-Range", "").startswith(f"bytes {offset}-"):
                    if offset:
                        partial.unlink(missing_ok=True)
                        continue
                    raise ValueError("Unexpected model download range")
                expected_total = _expected_total(response, offset) or expected_total
                if offset:
                    progress(_download_label(offset, expected_total))
                reported = offset
                with partial.open("ab" if offset else "wb") as out:
                    while block := response.read(256 * 1024):
                        if stopped.is_set():
                            return False
                        out.write(block)
                        offset += len(block)
                        if offset - reported >= 4 * 1024 * 1024:
                            reported = offset
                            progress(_download_label(offset, expected_total))
        except (URLError, OSError, http.client.HTTPException):
            stalled = 0 if offset > start_offset else stalled + 1
            if stalled >= 8:
                raise
            if stopped.wait(min(5, max(1, stalled))):
                return False
            continue
        if expected_total is None or offset >= expected_total:
            break
        stalled = 0 if offset > start_offset else stalled + 1
        if stalled >= 8:
            raise ValueError("Speech model download ended early")
        if stopped.wait(min(5, max(1, stalled))):
            return False
    if stopped.is_set():
        return False
    if not _valid(partial, expected):
        partial.unlink(missing_ok=True)
        raise ValueError("Speech model checksum mismatch")
    partial.replace(path)
    return True


def models(stopped, progress, *, vad_only=False):
    root = Path(os.environ.get("LOCALAPPDATA", Path.home()/".cache"))/"Shadow"/"speech"
    root.mkdir(parents=True, exist_ok=True)
    if not _download(root/"silero_vad.onnx", VAD_SHA, stopped, progress):
        return None
    if vad_only:
        return root
    folder = root/MODEL
    missing = {name for name, sha in FILES.items() if not _valid(folder/name, sha)}
    if not missing:
        return root
    archive = root/(MODEL+".tar.bz2")
    if not _download(archive, ARCHIVE_SHA, stopped, progress):
        return None
    progress("Installing Parakeet…")
    folder.mkdir(exist_ok=True)
    with tarfile.open(archive, "r|bz2") as bundle:
        for member in bundle:
            name = member.name.removeprefix(MODEL+"/")
            if name not in missing or not member.isfile():
                continue
            partial = folder/(name+".part")
            try:
                with bundle.extractfile(member) as source, partial.open("wb") as out:
                    while chunk := source.read(1024 * 1024):
                        if stopped.is_set():
                            return None
                        out.write(chunk)
                if not _valid(partial, FILES[name]):
                    raise ValueError("Invalid Parakeet model file")
                partial.replace(folder/name)
                missing.remove(name)
            finally:
                partial.unlink(missing_ok=True)
    if missing:
        raise ValueError("Incomplete Parakeet model")
    archive.unlink()
    return root


class AddressGate:
    """Accept direct addresses only, including a brief pause after the name."""
    greeting = r"^(?:(?:hey|hi|hello|okay|ok)[\s,.!?:-]+)?"
    prefix = re.compile(greeting + r"shadow(?=$|[\s,.:!?-])[\s,.:!?-]*", re.I)
    uncertain = re.compile(greeting + r"(?:show|shado|shallow|shadows|shadoo|sheddow)\b[\s,.:!?-]*", re.I)

    def __init__(self):
        self.until = None

    def accept(self, text, start, end):
        armed = self.until is not None and start <= self.until
        self.until = None
        match = self.prefix.match(text)
        if not match:
            return text if armed else ""
        command = text[match.end():]
        if not command:
            self.until = end + int(WAKE_SECONDS * RATE)
        return command


def foreground(samples):
    """Require several voiced frames above the floor before applying any gain."""
    import numpy as np
    frames = samples[:len(samples)//BLOCK*BLOCK].reshape(-1, BLOCK)
    return np.count_nonzero(np.mean(frames**2, axis=1) >= .012**2) >= 3


def clear_reply(samples, background, *, quiet=False):
    """Compare unamplified speech against the room just before the utterance."""
    import numpy as np

    def powers(audio):
        frames = audio[:len(audio)//BLOCK*BLOCK].reshape(-1, BLOCK)
        return np.mean(frames**2, axis=1)

    prior = powers(background)
    # Ignore occasional peaks in the background and require about 100 ms
    # of foreground speech at least 8 dB above sustained noise.
    if quiet:
        # Only consider softer, sustained speech when there is a usable
        # room baseline and at least 12 dB of separation from it.
        if len(prior) < 5:
            return False
        floor = np.percentile(prior, 35)
        return np.count_nonzero(powers(samples) >= max(.005**2, floor * 15.85)) >= 3
    floor = np.percentile(prior, 25) if len(prior) >= 10 else 0.
    return np.count_nonzero(powers(samples) >= max(.012**2, floor * 6.31)) >= 3


class Recognizer:
    def __init__(self, root, backend=None):
        import sherpa_onnx as sherpa
        self.root = root
        config = sherpa.VadModelConfig()
        vad = config.silero_vad
        vad.model = str(root/"silero_vad.onnx")
        vad.min_silence_duration = .32
        vad.min_speech_duration = .16
        self.detector = sherpa.VoiceActivityDetector(config, buffer_size_in_seconds=32)
        self.address = AddressGate()
        self.audio = deque(maxlen=32 * RATE // BLOCK)
        self.position = self.last_end = 0
        self.hearing = False
        self.reply_window = lambda: None
        self.reply_at_start = None
        self.profile = None
        self.recognizer = backend if backend is not None else self.load_model(root)

    def secure_microphone(self, stopped, progress, *, recalibrate=False):
        from core.voice_profile import VoiceProfile, extractor
        progress("Loading voice verification…")
        model = extractor(self.root, stopped, progress)
        if stopped.is_set():
            return
        self.profile = VoiceProfile(self.root, model, recalibrate=recalibrate, stopped=stopped)

    @staticmethod
    def load_model(root):
        import sherpa_onnx as sherpa
        folder = root/MODEL
        return sherpa.OfflineRecognizer.from_transducer(
            encoder=str(folder/"encoder.int8.onnx"), decoder=str(folder/"decoder.int8.onnx"),
            joiner=str(folder/"joiner.int8.onnx"), tokens=str(folder/"tokens.txt"),
            model_type="nemo_transducer", sample_rate=RATE, num_threads=4)

    def feed(self, block, progress):
        import numpy as np
        detector = self.detector
        self.audio.append(block)
        self.position += len(block)
        # Help Silero find softly spoken consonants. Keep the original samples
        # for the room comparison, speaker verification and transcription.
        gain = 1. / max(.25, float(np.max(np.abs(block))))
        detector.accept_waveform(block * gain)
        if (self.address.until is not None and self.position > self.address.until
                and not detector.is_speech_detected() and detector.empty()):
            self.address.until = None
            progress("")
        if self.hearing and not detector.is_speech_detected() and detector.empty():
            self.hearing = False
            progress("")
        if detector.is_speech_detected() and not self.hearing:
            # Bind even a soft utterance to the window at onset, before a
            # louder syllable or a new answer can change the reply target.
            self.hearing = True
            self.reply_at_start = self.reply_window()
            recent = np.concatenate(list(self.audio)[-72:])
            tail = recent[-8*BLOCK:]
            if foreground(tail) or (self.profile is not None and
                                    clear_reply(tail, recent[:-8*BLOCK], quiet=True)):
                progress("Speech detected…")
        while not detector.empty():
            reply = self.reply_at_start if self.hearing else self.reply_window()
            self.hearing = False
            start = detector.front.start
            end = start + len(detector.front.samples)
            detector.pop()
            offset = self.position - len(self.audio) * BLOCK
            audio = np.concatenate(self.audio)
            onset = max(0, start-offset)
            utterance = audio[onset:end-offset]
            # A fast follow-up should compete with room noise, not the
            # preceding command. Keep the older baseline for very short gaps.
            room_start = max(0, onset-2*RATE)
            if start - self.last_end >= 5*BLOCK:
                room_start = max(room_start, self.last_end-offset)
            background = audio[room_start:onset]
            quiet = not foreground(utterance)
            if quiet and (self.profile is None or not clear_reply(utterance, background, quiet=True)):
                self.last_end = end
                self.address.until = None
                progress("quiet")
                continue
            # Keep the initial consonants without leaking the previous phrase.
            first = max(self.last_end, start - int(.4 * RATE), offset)
            # In owner mode only transcribe the segment the speaker model
            # actually verifies. Adjacent speech may belong to someone else.
            samples = utterance if self.profile is not None else audio[first-offset:end-offset+int(.2 * RATE)]
            self.last_end = end
            samples = samples * min(30., .8 / max(.001, float(np.abs(samples).max())))
            if self.profile is not None:
                # Verify just this VAD segment, without the ASR pre-roll from
                # a previous speaker. Unknown voices never arm the wake word.
                if self.profile.owner is None:
                    ok = self.profile.enroll(utterance, self.transcribe(samples))
                    progress(self.profile.prompt(retry=not ok) or "Enrolled")
                    continue
                progress("Checking voice…")
                if not self.profile.accepts(utterance):
                    self.address.until = None
                    progress("short" if len(utterance) < .25*RATE else "speaker")
                    continue
            progress("Transcribing…")
            raw = self.transcribe(samples)
            if (self.profile is not None and self.address.until is None and
                    self.address.uncertain.match(raw)):
                raw = self.retry_address(raw, samples)
            text = self.address.accept(raw, start, end)
            if not text and raw:
                from core.voice import voice_intent
                if voice_intent(raw)[0] == "mute" and clear_reply(utterance, background, quiet=quiet):
                    text = raw
            # Associate an unaddressed reply with exactly the panel where it
            # started. It must never turn into a fresh command after dismissal.
            implicit = not text and reply is not None and not self.address.prefix.match(raw)
            if implicit:
                if reply != self.reply_window():
                    progress("")
                    continue
                if not clear_reply(utterance, background, quiet=quiet):
                    progress("noise")
                    continue
                text = raw
            if (any(c.isalpha() for c in text) or re.fullmatch(r"[1-4][.!?]?", text)) and not text.startswith(("[", "(", "*")):
                yield (reply, text) if implicit else text
                progress("")
            elif self.address.until is not None:
                progress("Go ahead…")
            else:
                progress("wake" if raw and not text else "unclear")

    def retry_address(self, raw, samples):
        """Re-decode a possible wake word. Never treat a sound-alike as permission."""
        import numpy as np
        active = np.flatnonzero(np.abs(samples) > .025)
        if not len(active):
            return raw
        retry = self.transcribe(samples[active[0]:active[-1]+1])
        prefix = self.address.prefix.match(retry)
        if prefix:
            original = self.address.uncertain.sub("", raw)
            words = lambda s: re.findall(r"\w+", s.casefold())
            if words(original) == words(retry[prefix.end():]):
                return retry
        return raw

    def transcribe(self, samples):
        import numpy as np
        active = np.flatnonzero(np.abs(samples) > .025)
        if not len(active):
            return ""
        phrase = samples[active[0]:active[-1]+1]
        # Short utterances sometimes loop. Retry with less silence, never
        # forward a looping transcript to the desktop agent.
        for audio in (samples, phrase):
            from core.cohere_stt import Nano
            if isinstance(self.recognizer, Nano):
                text = self.recognizer.decode(audio)
            else:
                stream = self.recognizer.create_stream()
                stream.accept_waveform(RATE, audio)
                self.recognizer.decode_stream(stream)
                text = stream.result.text.strip()
            if re.fullmatch(r"stop(?:[., ]+stop)+[.!]?", text, re.I):
                return "stop"
            if text and not re.search(r"\b(\w+)(?:[., ]+\1\b){2,}|█", text, re.I):
                return text
        return ""


def listen(stopped, ready, progress, heard, cache=None, reply_window=lambda: None, *,
           recalibrate=False, verify_speaker=True):
    import sounddevice as sd
    # The listener serializes sessions. Reuse weights only, never captured audio,
    # VAD state, or permission to accept a follow-up after the wake word.
    from core.cohere_stt import runtime, load
    directory = runtime()
    if cache:
        recognizer = Recognizer(cache["root"], cache["backend"])
    else:
        root = models(stopped, progress, vad_only=bool(directory))
        if stopped.is_set():
            return
        if directory:
            progress("Loading Cohere Nano…")
            recognizer = Recognizer(root, load(directory))
        else:
            progress("Loading Parakeet…")
            recognizer = Recognizer(root)
        if cache is not None:
            cache.update(root=root, backend=recognizer.recognizer)
    if verify_speaker or recalibrate:
        recognizer.secure_microphone(stopped, progress, recalibrate=recalibrate)
    recognizer.reply_window = reply_window
    if stopped.is_set():
        return
    progress("Opening microphone…")
    for attempt in range(3):
        try:
            _capture(recognizer, stopped, ready, progress, heard)
            return
        except sd.PortAudioError:
            if attempt == 2:
                raise
            progress("Reconnecting microphone…")
            if stopped.wait(.3):
                return
            recognizer = _fresh_listener(recognizer)


def _fresh_listener(previous):
    """Reuse the models and identity, never a partial phrase or an armed address."""
    fresh = Recognizer(previous.root, previous.recognizer)
    fresh.profile = previous.profile
    fresh.reply_window = previous.reply_window
    return fresh


input_level = 0.0


def microphones():
    """Use the default host API to avoid duplicate Windows audio endpoints."""
    import sounddevice as sd
    return {device["name"]: device["index"] for device in sd.query_devices()
            if device["max_input_channels"] and device["hostapi"] == sd.default.hostapi}


def _capture(recognizer, stopped, ready, progress, heard):
    global input_level
    from core.config_manager import get_setting
    from core.speaker import playback_echo
    import sounddevice as sd
    blocks = queue.Queue(maxsize=128)

    # Never splice audio across a dropped buffer. A discontinuity invalidates
    # both a partial command and a wake word heard just before the gap.
    gap = False

    def capture(data, frames, timing, status):
        nonlocal gap
        if blocks.full():
            gap = True
            return
        blocks.put_nowait((gap or status.input_overflow, data[:, 0].copy()))
        gap = False

    if stopped.is_set():
        return
    name = get_setting("voice_device")
    device = microphones()[name] if name else None
    input_level = 0.
    with sd.InputStream(device=device, samplerate=RATE, channels=1, dtype="float32",
                        blocksize=BLOCK, callback=capture) as mic:
        ready()
        progress(recognizer.profile.prompt() if recognizer.profile is not None else "")
        missed = 0
        while not stopped.is_set():
            if not mic.active:
                raise sd.PortAudioError("Microphone stream stopped")
            try:
                reset, block = blocks.get(timeout=.1)
            except queue.Empty:
                # Silence still delivers zero-valued frames. A missing callback
                # means capture stalled, even if PortAudio reports an active mic.
                missed += 1
                if missed >= 20:
                    raise sd.PortAudioError("Microphone stream stopped delivering audio")
                continue
            missed = 0
            if reset:
                recognizer = _fresh_listener(recognizer)
                progress("gap")
            input_level = max(input_level * .8, min(1., float(abs(block).max()) * 4))
            if playback_echo(block):
                block.fill(0)
            for text in recognizer.feed(block, progress):
                if not stopped.is_set():
                    heard(text)
