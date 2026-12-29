"""Local speech input and live steering for the native command bar."""
import logging
import re
import threading

# Only the native listener publishes speech activity. A pending send can
# wait for an in-progress correction without blocking microphone capture.
speaking = threading.Event()
SPEECH_ACTIVITY = ("Speech detected…", "Checking voice…", "Transcribing…")


_FOLLOW = re.compile(
    r"^(?:and\s+)?(?:while you(?:['’]re| are| were) (?:at it|added|at an?(?= (?:open|check|hover|start|search|play)\b)|doing (?:that|this))|"
    r"(?:when|once) you(?:['’]re| are) (?:done|finished)(?: with (?:it|that))?|"
    r"after (?:that|this|you finish)|and then|also|next up|one more thing)"
    r"\b[\s,.:;-]*(?:also\s+)?", re.I)
_EDIT = re.compile(
    r"^(?:actually[,\s]+)?instead of\s+(?:(?:saying|typing|writing|sending)\s+)?"
    r"(.+?)(?:\s*,\s*|\s+)(?:please\s+)?(?:say|type|write|send|use)\s+(.+)$", re.I)


def _message_body(command):
    # Prefer an explicit content marker in "send a message to Alex saying hi".
    marker = re.search(r"\b(?:saying|that says|with the text)\s+",command,re.I)
    if not marker:
        marker = re.search(r"\b(?:say|write|type|send|text)\s+",command,re.I)
    if marker:
        return re.compile(r"(?!to\b)(.+?)(?=\s+(?:to|through|via|on|in)\s+|$)",re.I).match(command,marker.end())


def correction(command, old, new, *, wording=False):
    """Only replace one whole phrase. Never silently change multiple recipients/fields."""
    old = old.strip(" '\"“”.,")
    if not old:
        return None
    if wording:
        # Limit spoken wording edits to content, excluding names and app suffixes.
        body = _message_body(command)
        if not body:
            return None
        updated = correction(body[1],old,new)
        return command[:body.start(1)] + updated + command[body.end(1):] if updated else None
    phrase = re.compile(r"(?<!\w)" + re.escape(old) + r"(?!\w)", re.I)
    if not phrase.search(command) and old.casefold() in ("high","hi"):
        # A common speech homophone. Only match an existing greeting.
        phrase = re.compile(r"^hi\b", re.I)
    if len(phrase.findall(command)) != 1:
        return None
    return phrase.sub(lambda _: new.strip(" '\"“”"), command)


def contact_reply(text, choices):
    """Resolve explicit spoken selections without treating free speech as approval."""
    text = re.sub(r"^(?:(?:hey shadow|shadow|i meant|i mean|it['’]s|it is|the name is|send it to|no)[, ]+)+",
                  "", text.strip(), flags=re.I).strip(" .,!?\n")
    key = text.casefold()
    if not text or len(text)>100 or not text.isprintable() or text.startswith("@"):
        return ""
    # A user can spell an unfamiliar name while the recipient prompt is open.
    # Keep this scoped to name replies so dictated messages stay verbatim.
    spelling = re.fullmatch(r"(?:(?:spelled|spelt|spell)\s+)?([a-z](?:[ .,-]+[a-z]){2,})",key)
    if spelling:
        return re.sub(r"[^a-z]", "", spelling[1]).title()
    for i, ordinal in enumerate(("first","second","third","fourth")):
        if re.fullmatch(r"(?:the |number )?(?:" + ordinal + "|" + ("one","two","three","four")[i]
                        + "|" + str(i+1) + r")(?: one)?",key):
            return choices[i] if i < len(choices) else ""
    if key in ("yes","yeah","correct","that one"):
        return choices[0] if len(choices)==1 else ""
    if key in ("no","nope","none","none of those","approve","confirm"):
        return ""
    return text


def is_contact_answer(text):
    """A fresh command during a name prompt steers away from the lookup."""
    if _FOLLOW.match(text):
        return False
    return not re.match(
        r"^(?:(?:hey )?shadow[ ,]+)?(?:(?:please|actually|can you|could you)[ ,]+)?"
        r"(?:open|launch|play|search|find|switch|show|close|start|go|check|write|type|"
        r"click|hover|read|navigate|delete|stop|cancel|what|which|where)\b", text.strip(), re.I)


def voice_intent(text, current=None):
    text = re.sub(r"^(?:hey\s+)?shadow\b[,: ]*", "", text.strip(), flags=re.I).strip()
    text = re.sub(r"\b(on|in|through|using|via|open|launch) what(?:['’]s|s)?\s*(?:sap|app)\b",
                  r"\1 WhatsApp",text,flags=re.I)
    key = re.sub(r"^please\s+|[.!?, ]+$", "", text.casefold())
    if not key:
        return "ignore", ""
    if re.fullmatch(r"(?:(?:can|could|would) you )?(?:please )?(?:"
                    r"stop listening(?: to me)?|(?:turn|switch) off (?:the |your )?(?:voice mode|mic|microphone|listening)|"
                    r"mute(?: (?:the |your )?(?:mic|microphone|yourself))?|(?:mic|microphone|voice mode) off|"
                    r"go (?:on )?mute|pause listening)(?:,? please)?", key):
        return "mute", ""
    if key in ("stop","cancel","stop everything","cancel everything","stop all","cancel all"):
        return "cancel", ""
    if key in ("stop that","stop the task","stop doing that","cancel that","stop this task","cancel current task","stop the current task","cancel the current task"):
        return "cancel", ""
    if key in ("pause","pause task","pause the task","hold on"):
        return "pause", ""
    if key in ("resume","resume task","resume the task","continue","carry on"):
        return "resume", ""
    if key in ("approve","proceed","yes","confirm"):
        return "ignore", ""
    edit = _EDIT.fullmatch(text)
    replace = re.fullmatch(r"(?:actually[,\s]+)?(?:stop (?:that|this) and |instead[,\s]+|change (?:that|it) to )(.+)",text,re.I)
    if not replace:
        replace = re.fullmatch(r"(?:actually[,\s]+)?(.+?)\s+instead[.!]?",text,re.I)
    if edit:
        wording = bool(re.match(r"^(?:actually[,\s]+)?instead of (?:saying|typing|writing|sending)\b",text,re.I))
        updated = correction(current, *edit.groups(), wording=wording) if current else None
        return ("replace",updated) if updated else ("unmatched","")
    if replace:
        previous = current
        if not previous:
            return "unmatched", ""
        updated = replace.group(1)
        wording = re.fullmatch(r"(?:say|write|type|send)\s+(.+)",updated,re.I)
        if wording and not re.search(r"\s+(?:to|through|via|on)\s+",updated,re.I):
            body = _message_body(previous)
            if not body:
                return "unmatched",""
            updated = previous[:body.start(1)] + wording[1] + previous[body.end(1):]
        return "replace", updated
    if re.match(r"^(?:actually[,\s]+)?instead of\b",text,re.I):
        return "unmatched", ""
    task = _FOLLOW.sub("",text).strip()
    if not task:
        return "ignore", ""
    if not current:
        return "run", task
    if _FOLLOW.match(text):
        return "steer", current + "\nAlso: " + task
    return "steer", task


def mute_chime():
    """Play a soft descending fifth independently of speech playback."""
    def play():
        import numpy as np
        import sounddevice as sd
        try:
            rate = int(sd.query_devices(kind="output")["default_samplerate"])
            t = np.arange(int(rate * .48)) / rate
            audio = np.zeros_like(t)
            for delay, pitch, level in ((0, 880, .15), (.105, 587.33, .18)):
                age = np.maximum(0, t - delay)
                phase = 2 * np.pi * pitch * age
                envelope = (1 - np.exp(-age * 320)) * np.exp(-age * 13)
                audio += level * envelope * (np.sin(phase) + .14 * np.sin(2 * phase))
            audio *= np.minimum(1, (.48 - t) * 80)
            with sd.OutputStream(samplerate=rate, channels=1, dtype="float32") as output:
                output.write(audio.astype("float32"))
        except (sd.PortAudioError, ValueError, OSError):
            logging.exception("Mute chime playback failed")

    threading.Thread(target=play, name="mute-chime", daemon=True).start()


class Listener:
    def __init__(self, events):
        from core.config_manager import get_setting
        self.mode = get_setting("voice_input")
        self.events = events
        self.active = self.ready = False
        self.session = 0
        self.status = ""
        self._stopped = threading.Event()
        self._lock = threading.Lock()
        self._model_cache = {}
        self.reply_window = None

    def start(self, *, recalibrate=False):
        if self.active or self.mode == "off" or (recalibrate and self.mode != "owner"):
            return
        self.session += 1
        self.active = True
        self._stopped = threading.Event()
        threading.Thread(target=self._listen, args=(self.session, self._stopped, recalibrate, self.mode), daemon=True).start()

    def stop(self):
        self._stopped.set()
        self.active = self.ready = False
        self.status = ""
        self.session += 1

    def _listen(self, session, stopped, recalibrate=False, mode="owner"):
        from core.speech import HINTS, listen
        enrolling = False
        def progress(label):
            nonlocal enrolling
            if label.startswith("Voice setup"):
                enrolling = True
                self.events.put(("voice_setup", (session, label)))
                return
            if enrolling:
                if label == "Enrolled":
                    enrolling = False
                    self.events.put(("voice_setup",(session,"")))
                    label = ""
                else:
                    return
            if label in SPEECH_ACTIVITY or label == "Go ahead…":
                speaking.set()
            else:
                speaking.clear()
            if label in HINTS:
                self.events.put(("voice_hint", (session, HINTS[label])))
                return
            self.events.put(("voice_status", (session, label)))

        try:
            with self._lock:
                if stopped.is_set():
                    return
                try:
                    listen(stopped,
                           lambda: self.events.put(("voice_ready", session)),
                           progress,
                           lambda text: self.events.put(("speech", (session, text))),
                           cache=self._model_cache, reply_window=lambda: self.reply_window,
                           recalibrate=recalibrate, verify_speaker=mode != "anyone")
                finally:
                    speaking.clear()
        except Exception:
            logging.exception("Local speech recognition stopped")
        finally:
            self.events.put(("voice_closed", session))
