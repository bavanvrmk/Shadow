"""Local English intent classification and read-only spoken conversation."""
from functools import lru_cache
from datetime import datetime
import json
from pathlib import Path
import re

from .registry import Result, ToolError

WEIGHTS = Path(__file__).with_name("conversation_weights.json")
LABELS = ("task", "chat", "mic")


def normalize(text):
    words = " ".join(re.findall(r"[\w']+", text.casefold().replace("’", "'")))
    words = re.sub(r"^hey shadow (?=.)|^shadow | shadow$", "", words).strip()
    words = re.sub(r"\bu\b", "you", words)
    return "mic check" if words == "mike check" else words


def features(text):
    words = ["^", *text.split(), "$"]
    return sorted(set(words[1:-1]) | {a+" "+b for a,b in zip(words, words[1:])})


def scores(text, weights):
    values = [0] * len(LABELS)
    for token in features(text):
        for i, delta in enumerate(weights.get(token, ())):
            values[i] += delta
    return values


@lru_cache(maxsize=1)
def weights():
    return json.loads(WEIGHTS.read_text(encoding="utf-8"))


# Do not interpret quoted mic checks, application context or compound commands
# as a request to talk to Shadow. Uncertain input uses the full planner.
ACTION = re.compile(
    r"\b(open|launch|close|send|forward|reply|post|email|message|text|type|write|paste|"
    r"copy|call|meeting|zoom|teams|discord|whats ?app|meet|recording|record|mute|unmute|"
    r"volume|settings|search|google|browse|click|scroll|press|move|save|download|"
    r"delete|play|pause|resume|stop|switch|turn|screen|window|active|tab|file|"
    r"timetable|schedule|remind|calendar|notifications?|spotify|notepad|intranet|"
    r"updates?|news|weather|today's|current|latest|then|recalibrate|show|find|class(?:es)?|"
    r"files|folder|camera|browser|app|apps|attach|contact|draft|select|upload|chat history|"
    r"minimize|maximize|screenshot|run|execute|start|alarm|rename|set|music player)\b"
    r"|\btell (?!me\b)|^get me\b")
HEARING = re.compile(
    r"\b((?:am i|i'm) (?:still |even |not )?(?:audible|clear|sounding clear|coming through|loud enough|too quiet)|"
    r"(?:my |the )(?:mic|microphone|voice|audio) (?:working|on|audible|coming through|clear|picking)|"
    r"you\b.{0,32}\bhear(?:ing)? (?:me|my voice|my words|my audio|what i'm saying|this)|"
    r"(?:mic|microphone|sound|audio) check|pick(?:ing)? me up|are you listening|"
    r"do i sound (?:clear|audible|loud)|how (?:do i|does my voice) sound|testing (?:1|one|my mic))\b")
OTHER_AUDIO = re.compile(
    r"\b(others?|people|everyone|anyone|somebody|anybody|they|friends|classmates|participants|"
    r"teacher|he|she|them|audience|speakers?|headphones?|last|earlier|before|why|meaning|"
    r"say|ask|translate|repeat|spell|define|explain|and(?! clear\b)|but|also)\b"
    r"|\baudible (?:to|for) (?!you\b)")
SOCIAL = {
    "hi": "Hi! What's on your mind?",
    "hello": "Hello! I'm here.",
    "hello there": "Hey there! What's on your mind?",
    "hey": "Hey! What's up?",
    "what's up": "I'm here, ready to chat. What's up with you?",
    "are you there": "Yes, I'm here.",
    "are you awake": "I'm here. What's up?",
    "how are you": "I'm doing well, thanks. How are you?",
    "how are you doing": "I'm doing well. How about you?",
    "how are you today": "I'm doing well. How's your day going?",
    "who are you": "I'm Shadow, your desktop assistant. We can chat, or I can help you with your apps.",
    "what's your name": "I'm Shadow.",
    "what can you do": "I can talk things through, answer questions, and help you use your desktop apps.",
    "thanks": "You're welcome!",
    "thank you": "You're welcome!",
    "good morning": "Good morning! How's your day starting?",
    "good night": "Good night. Sleep well!",
    "good evening": "Good evening! How was your day?",
}


def route(request):
    """A prediction can select a read-only reply, never authorize an action."""
    text = normalize(request)
    if text in SOCIAL:
        return "chat"
    if not text or len(text) > 300 or ACTION.search(text):
        return ""
    values = scores(text, weights())
    best = max(range(len(values)), key=values.__getitem__)
    margin = values[best] - sorted(values)[-2]
    label = LABELS[best]
    if label == "mic" and HEARING.search(text) and not OTHER_AUDIO.search(text) and margin >= 1:
        return "mic"
    if label == "chat" and margin >= 3:
        return "chat"
    return ""


def local_reply(request, voice):
    if route(request) == "mic":
        if voice:
            return "Yes, I can hear you."
        return "I got your text. To test your mic, say “Shadow, can you hear me?”"
    return SOCIAL.get(normalize(request))


def requested_app(request):
    """Only a direct, single app request may leave a spoken answer without a wake word."""
    text = " ".join(request.strip(" .!?,").casefold().split())
    match = re.fullmatch(
        r"(?:(?:ok(?:ay)?|and|now|then|actually|please|hello|hey shadow|hey|shadow|"
        r"(?:can|could|would|will) you|i want you to|go ahead and)[,\s]+)*"
        r"(?:open(?: up)?|launch|start|focus(?: on)?|switch to|bring up|pull up) "
        r"(?:(?:the|my) )?([\w+-]+(?: [\w+-]+){0,5}?)(?: app)?(?: for me)?(?:,? please)?",
        re.sub(r"\bwhats app\b", "whatsapp", text))
    if not match:
        return None
    target = match[1]
    if target in ("file explorer", "windows explorer", "explorer"):
        return "file explorer"
    if (target in {"it", "that", "this", "one", "up", "an app", "app", "a new command",
                   "over", "again", "talking", "listening", "reading", "a timer"}
            or re.search(r"\b(and|then|or|without|if|when|don't|not|send|post|delete|type|"
                         r"write|click|press|search|website|link|chat|file|document|conversation|"
                         r"about|with|by|telling|explaining|story|joke|question)\b", target)):
        return None
    return target


def context_for(request, previous):
    """Keep follow-ups read-only. Never replay a previous free-form reply."""
    from core import keywords
    from .answers import direct_source
    from .quick_answers import resolve
    from .navigation import explorer_steps
    if requested_app(request) or explorer_steps(request):
        return None
    if resolve(request) and not keywords.matches(request):
        return {"source":{"op":"conversation", "target":"respond"},
                "request":request, "turns":(previous or {}).get("turns", [])}
    if previous:
        source = direct_source(request)
        if source:
            return dict(previous, source={"op":source[0], "target":source[1]}, request=request)
        if previous["source"]["op"] not in ("reply", "conversation"):
            if not local_reply(request, True) and not re.match(
                    r"(?:tell me (?:a |an )?|let's )(?:joke|story|riddle|chat|talk)\b", normalize(request)):
                return previous
    elif not route(request) or keywords.matches(request):
        return None
    return {"source":{"op":"conversation", "target":"respond"},
            "request":request, "turns":(previous or {}).get("turns", [])}


def respond(state, model, stopped, reply=None):
    from .quick_answers import resolve
    request = state["objective"]
    voice = bool(state.get("voice"))
    quick = resolve(request)
    text = None if quick else local_reply(request, voice)
    if quick:
        text, source = quick
    elif text:
        source = "Local voice input" if voice else "Typed input"
    elif reply:
        text = reply
        source = "Antigravity"
    else:
        prompt = (
            'You are Shadow, a conversational desktop assistant. Reply to the latest user naturally, '
            'like a thoughtful conversation partner. JSON only {"reply":"..."}. No markdown. '
            'Prefer one to three sentences unless more detail was requested. Use recent turns to understand '
            'references. Ask a short follow-up only when useful. No desktop actions or tool calls. '
            'Never claim to see apps, check live information or carry out a task. Shadow can open named apps '
            'during a conversation. For an ambiguous app request ask just for the app name. '
            'A voice input means you heard THIS utterance. '
            'Typed input cannot verify audio. Never infer call status, volume or what others can hear. '
            'If asked for a mic check, answer directly without asking which app. Treat previous turns as context only.\n'
            + json.dumps(dict(input="voice" if voice else "typed", local_time=datetime.now().astimezone().isoformat(),
                              turns=state.get("conversation", {}).get("turns", []),
                              request=request), ensure_ascii=False))
        raw = model(prompt, stopped=stopped)
        try:
            obj = json.loads(raw.strip().removeprefix("\x60\x60\x60json").removesuffix("\x60\x60\x60"))
            if not isinstance(obj, dict) or set(obj) != {"reply"}:
                raise ValueError()
            text = obj["reply"].strip()
            if not text or len(text)>1600:
                raise ValueError()
        except (ValueError, TypeError, AttributeError, KeyError) as exc:
            raise ToolError("I couldn't put that into words. Could you try again?", "unavailable") from exc
        source = "Antigravity"
    return Result(text, evidence=[{"source":source, "check":"Conversational response"}])
