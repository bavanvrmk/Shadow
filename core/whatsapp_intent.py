"""Parse direct WhatsApp requests locally. No default recipient or message."""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Message:
    recipient: str
    body: str

    @property
    def ready(self):
        return bool(self.recipient and self.body)


_CHANNEL = re.compile(r"\bwhats\s*app\b", re.I)
_SUFFIX = re.compile(r"\s+(?:through|via|using|on|in|over|by)\s+whats\s*app(?:\s+please)?[.?!]*$", re.I)
_NAME = r"[\w][\w .’'-]{0,69}"
_PATTERNS = [
    rf"(?:open\s+)?whats\s*app\s+(?:and\s+)?search\s+for\s+(?P<name>{_NAME}?)\s+(?:and\s+)?send\s+(?P<body>.+)",
    rf"(?:send|intimate|say|pass|convey|drop|text|forward)\s+(?:a\s+message\s+)?(?P<body>.+)\s+to\s+(?P<name>{_NAME})",
    rf"(?:message|msg|text|tell|whats\s*app|send\s+(?:a\s+)?message\s+to)\s+(?P<name>{_NAME}?)(?:\s*[:,]\s*|\s+(?:saying|that\s+says|and\s+say)\s+)(?P<body>.+)",
    rf"(?:send|message|msg|text|tell|whats\s*app)\s+(?P<name>{_NAME}?)\s+(?P<body>['\"“].+['\"”]|(?:hi+|he+y+|he+l+o+|good\s+(?:morning|evening))\b.*)",
    r"(?:message|msg|text|tell|whats\s*app|send\s+to)\s+(?P<name>[\w’'-]+)\s+(?P<body>.+)",
]


def parse_message(command):
    text = command.strip()
    if not _CHANNEL.search(text):
        return None
    if re.fullmatch(r"(?:(?:please )?(?:open|start|launch|close|quit) )?whats\s*app[.!]?", text, re.I):
        return None
    if re.search(r"\b(?:docx|attached|attachment|export|research|report file)\b", text, re.I):
        return None
    text = re.sub(r"^(?:(?:hey+|hi+|hello+|please|can you|could you|i wanna|i want to|i'd like to|pls|just)[\s,!?.]+)+", "", text, flags=re.I)
    text = _SUFFIX.sub("", text)
    text = re.sub(r"^send\s+(?:a\s+)?whats\s*app\s+(?:message\s+)?to\s+", "message ", text, flags=re.I)
    text = re.sub(r"^send\s+(?:a\s+)?message\s+to\s+", "message ", text, flags=re.I)
    text = re.sub(r"^send\s+(?:a\s+)?whats\s*app\s+message\s+", "send ", text, flags=re.I)
    text = re.sub(r"^(?:on\s+)?whats\s*app\s+(?=send |message |say |text |intimate )", "", text, flags=re.I)
    if re.match(r"^(?:start|launch|open|close|quit)\s+whats\s*app[.!]?$", text, re.I):
        return None
    if not re.match(r"(?:open\s+whats\s*app\s+and\s+search|send|message|msg|text|intimate|say|pass|convey|drop|tell|forward|whats\s*app)\b", text, re.I):
        return None
    for pattern in _PATTERNS:
        match = re.fullmatch(pattern, text, re.I)
        if not match:
            continue
        name = match['name'].strip(" .")
        body = match['body'].strip()
        body = re.sub(r"^a\s+(?=(?:hi+|he+y+|he+l+o+)\b)", "", body, flags=re.I)
        if (body[:1], body[-1:]) in [('"', '"'), ("'", "'"), ("“", "”")]:
            body = body[1:-1].strip()
        if (name.lower() in {"to", "a", "my", "the", "someone"} or
                body.lower() in {"it", "this", "a message", "message", "a", "the file"} or
                re.search(r"\b(?:and|or|through|via|using)\b", name, re.I)):
            break
        if name and body and len(body) <= 4000 and not any(ord(c) < 32 for c in name+body):
            return Message(name, body)
    return Message("", "")


def message_step(command):
    intent = parse_message(command)
    if intent is not None:
        return {"action": "whatsapp_message", "target": command,
                "description": f"Review WhatsApp message for {intent.recipient}" if intent.ready else "Specify the contact and message"}
