"""Local interruptible voice output. No command or document audio leaves the PC."""
from concurrent.futures import ThreadPoolExecutor
from collections import deque
import time
import logging
import os
from pathlib import Path
import re
import tarfile
import threading
from tempfile import TemporaryDirectory

NAME = "sherpa-onnx-supertonic-3-tts-int8-2026-05-11"
DIGEST = "82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427"
ROOT = Path(os.environ.get("LOCALAPPDATA", Path.home()/".cache"))/"Shadow"/"speech"
_lock = threading.Lock()
_synth = ThreadPoolExecutor(max_workers=1, thread_name_prefix="Shadow speech")
_model_lock = threading.Lock()
_model = None
_cancel = threading.Event()
_reference = deque(maxlen=28)
_last_output = 0.


def playback_echo(block):
    """Match the mic to the recent output waveform before speech detection."""
    if time.monotonic() - _last_output > .65:
        return False
    import numpy as np
    if np.max(np.abs(block)) < .003:
        return False
    frames = tuple(_reference)
    if not frames:
        return False
    audio = np.concatenate(frames)
    if len(audio) < len(block):
        return False
    # Normalized sliding correlation tolerates volume and device latency.
    energy = np.cumsum(np.r_[0., audio*audio], dtype=np.float64)
    windows = energy[len(block):] - energy[:-len(block)]
    cross = np.correlate(audio, block, mode="valid")
    power = windows * np.dot(block, block)
    return bool(np.any(cross*cross > .57**2 * np.maximum(power, 1e-10)))


def _reference_audio(samples, rate):
    import numpy as np
    global _last_output
    if time.monotonic() - _last_output > .65:
        _reference.clear()
    ref = np.interp(np.arange(0,len(samples),rate/16000), np.arange(len(samples)), samples)
    _reference.append(ref.astype(np.float32))
    _last_output = time.monotonic()



def install():
    from core.speech import _download
    folder = ROOT/NAME
    if (folder/".ready").is_file():
        return folder
    ROOT.mkdir(exist_ok=True, parents=True)
    archive = ROOT/(NAME+".tar.bz2")
    _download(archive, DIGEST, threading.Event(), lambda _: None,
              release="https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/")
    with TemporaryDirectory(dir=ROOT) as temp, tarfile.open(archive, "r|bz2") as bundle:
        for item in bundle:
            if item.isfile() and item.name.startswith(NAME+"/"):
                bundle.extract(item, temp, filter="data")
        staged = Path(temp)/NAME
        (staged/".ready").write_text(DIGEST)
        staged.rename(folder)
    archive.unlink(missing_ok=True)
    return folder


def model():
    with _model_lock:
        return _load_model()


def _load_model():
    global _model
    import sherpa_onnx as sherpa
    if _model is None:
        root = install()
        voice = sherpa.OfflineTtsSupertonicModelConfig(
            duration_predictor=str(root/"duration_predictor.int8.onnx"),
            text_encoder=str(root/"text_encoder.int8.onnx"),
            vector_estimator=str(root/"vector_estimator.int8.onnx"),
            vocoder=str(root/"vocoder.int8.onnx"), tts_json=str(root/"tts.json"),
            unicode_indexer=str(root/"unicode_indexer.bin"), voice_style=str(root/"voice.bin"))
        config = sherpa.OfflineTtsConfig(model=sherpa.OfflineTtsModelConfig(supertonic=voice, num_threads=3))
        if not config.validate():
            raise RuntimeError("Invalid voice model")
        _model = sherpa.OfflineTts(config)
    return _model


def warm():
    def load():
        if _model_lock.locked():
            return
        try:
            model()
        except Exception:
            logging.exception("Voice output unavailable")
    threading.Thread(target=load, daemon=True).start()


_SMALL = ("zero one two three four five six seven eight nine ten eleven twelve "
          "thirteen fourteen fifteen sixteen seventeen eighteen nineteen").split()


def _number(value):
    if value < 20:
        return _SMALL[value]
    tens, ones = divmod(value, 10)
    return ("", "", "twenty", "thirty", "forty", "fifty")[tens] + (" " + _SMALL[ones] if ones else "")


def _time(match):
    hour, minutes, suffix = match.groups()
    minute = int(minutes or 0)
    words = _number(int(hour))
    if minute:
        words += (" oh " if minute < 10 else " ") + _number(minute)
    elif not suffix:
        words += " o'clock"
    if suffix:
        words += " ay em" if suffix.lower().startswith("a") else " pee em"
    return words


def spoken_text(text):
    """Expand clock times and course codes only in speech. Leave display text intact."""
    text = re.sub(r"\bshadow\b", "the assistant", text, flags=re.I)
    text = re.sub(r"https?://\S+", "link", text)
    text = re.sub(r"[*_\x60#]+", " ", text)
    text = re.sub(r"(?i)\b([01]?\d|2[0-3])(?=:|\s*[ap]\.?m\b)(?::([0-5]\d))?"
                  r"(?:\s*([ap]\.?m))?\b(?!:)", _time, text)
    # Avoid spelling out ordinary words in all-caps notices.
    text = re.sub(r"\b(?:[A-Z]{2,3}|[B-DF-HJ-NP-TV-Z]{4,6}|CCEB|HTTP|HTML|JSON|XLSX|DOCX)\b",
                  lambda m: m[0].lower() if m[0] in {
                      "THE","AND","FOR","TO","OF","IN","ON","AT","IS","YOU","ARE","NOT","NO","OK",
                      "NEW","NOW","YES","HAS","ALL","CAN","WAS","BUT","ANY","DAY","OUT","ONE","TWO"
                  } else " ".join(m[0]), text)
    return " ".join(text.split())


def phrases(text):
    """Use short, complete clauses for low startup delay and natural pauses."""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        while len(sentence) > 145:
            split = max(sentence.rfind(mark, 55, 145) for mark in (", ", "; ", ": "))
            if split < 0:
                split = sentence.rfind(" ", 1, 145)
            end = split + 1 if split > 0 else 145
            yield sentence[:end].strip()
            sentence = sentence[end:].strip()
        if sentence:
            yield sentence


def stop():
    _cancel.set()


def _windows(text, token, rate=1.0):
    import comtypes
    from comtypes.client import CreateObject
    comtypes.CoInitialize()
    try:
        voice = CreateObject("SAPI.SpVoice", dynamic=True)
        choices = voice.GetVoices()
        for i in range(choices.Count):
            if "Zira" in choices.Item(i).GetDescription():
                voice.Voice = choices.Item(i)
                break
        voice.Rate = 1 + round((rate-1)*12)
        voice.Speak(text, 1 | 16)  # asynchronous, never interpret source text as XML
        paused = False
        while not voice.WaitUntilDone(40):
            if not paused:
                try:
                    token.advance(voice.Status.InputWordPosition, len(text))
                except (AttributeError, OSError):
                    pass
            if paused != token.paused.is_set():
                paused = token.paused.is_set()
                if paused:
                    voice.Pause()
                else:
                    voice.Resume()
            if token.is_set():
                voice.Speak("", 3)
                break
    finally:
        comtypes.CoUninitialize()



class Playback(threading.Event):
    def __init__(self):
        super().__init__()
        self.paused = threading.Event()
        self.finished = threading.Event()
        self.display = ""
        self.caption = ("", 0)

    def advance(self, position, total):
        """Follow the playback cursor. Word boundaries within a phrase are approximate."""
        words = self.display.split()
        if words:
            offset = position * len(self.display) // max(1, total)
            index = min(len(words)-1, self.display[:offset].count(" "))
            start = index // 9 * 9
            self.caption = (" ".join(words[start:start+9]), index-start)


def _generate(text, speed, token):
    import sherpa_onnx as sherpa
    if token.is_set():
        return
    config = sherpa.GenerationConfig()
    config.num_steps = 5
    config.sid = 7
    config.speed = speed
    config.extra = {"lang":"en", "silence_duration":"0.12"}
    return model().generate(text, config)


def _stream(text, speed, token):
    """Generate the next phrase while the output device plays this one."""
    import sounddevice as sd
    import numpy as np
    chunks = iter(phrases(token.display or text))
    current = next(chunks)
    future = _synth.submit(_generate, spoken_text(current), speed, token)
    with sd.OutputStream(samplerate=model().sample_rate, channels=1, dtype="float32",
                         latency="low") as stream:
        rate = model().sample_rate
        while future:
            while not future.done():
                if token.wait(.02):
                    stream.abort()
                    return
            audio = future.result()
            if token.is_set():
                stream.abort()
                return
            following = next(chunks, None)
            future = _synth.submit(_generate, spoken_text(following), speed, token) if following else None
            token.display = current
            current = following
            samples = np.asarray(audio.samples, dtype=np.float32)
            for start in range(0, len(samples), 1024):
                while token.paused.is_set() and not token.wait(.03):
                    pass
                if token.is_set():
                    stream.abort()
                    return
                part = samples[start:start+1024]
                _reference_audio(part, rate)
                token.advance(start, len(samples))
                stream.write(part)


def say(text, *, rate=1.0):
    global _cancel
    stop()
    token = _cancel = Playback()
    from core.config_manager import get_setting
    mode = get_setting("answer_voice")
    original = token.display = " ".join(text.split())
    token.advance(0,1)
    text = spoken_text(text)
    if mode == "off" or not text:
        token.finished.set()
        return token
    rate = min(1.2, max(.8, rate))

    def play():
        with _lock:
            try:
                if token.is_set():
                    return
                if mode == "supertonic" and (ROOT/NAME/".ready").is_file():
                    try:
                        _stream(text, 1.06 * rate, token)
                        return
                    except Exception:
                        logging.exception("Neural playback unavailable, switching to Windows speech")
                elif mode == "supertonic":
                    warm()
                if not token.is_set():
                    token.display = original
                    _windows(text, token, rate)
            except Exception:
                logging.exception("Unable to play spoken answer")
            finally:
                token.finished.set()
    threading.Thread(target=play, daemon=True).start()
    return token
