"""Read recent WhatsApp Desktop chats via Windows accessibility, without a query."""
from dataclasses import dataclass, field
from datetime import date, timedelta, datetime
from itertools import islice
import re
import time

from core import whatsapp_desktop as wa

STAMP = re.compile(r" (today|yesterday|\d{1,2}:\d{2}(?:\s*[ap]m)?|\d{1,2}/\d{1,2}/\d{4}|"
                   r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)$", re.I)
# Retain notices, corrections and context locally before sending bounded excerpts.
NOTICE = re.compile(
    r"\b(cancel\w*|called off|call off|postpon\w*|reschedul\w*|suspend\w*|"
    r"class(?:es)?|lectures?|labs?|sessions?|periods?|faculty|professor|"
    r"free hour|holiday|(?:day|is|are) off|on leave|absent|unavailable|won['’]?t (?:be )?(?:take|taking|come|coming)|"
    r"no \w+ (?:tomorrow|today)|(?:sir|ma['’]?am|mam) (?:will not|is not|won['’]?t)|"
    r"no (?:need to come|college|school)|as usual|retract\w*|ignore (?:the )?previous|"
    r"(?:moved|shifted) to|will not be held|not happening|not coming|no longer|reinstated)\b", re.I)


def sent_day(label, today):
    label = label.strip().lower()
    if label == "today" or re.fullmatch(r"\d{1,2}:\d{2}(?:\s*[ap]m)?", label):
        return today
    if label == "yesterday":
        return today - timedelta(days=1)
    weekdays = ("monday","tuesday","wednesday","thursday","friday","saturday","sunday")
    if label in weekdays:
        weekday = weekdays.index(label)
        return today - timedelta(days=(today.weekday()-weekday) % 7)
    try:
        return datetime.strptime(label, "%d/%m/%Y").date()
    except ValueError:
        return None


def rows(auto, side, today):
    for row, _ in auto.WalkControl(side, maxDepth=5):
        if row.ControlTypeName != "DataItemControl" or row.IsOffscreen:
            continue
        first = row.GetFirstChildControl()
        if not first or first.ControlTypeName != "DataItemControl":
            continue
        cell = next((n for n, _ in auto.WalkControl(first, maxDepth=4)
                     if n.ControlTypeName == "DataItemControl"), None)
        if not cell:
            continue
        label = " ".join(cell.Name.split())
        match = STAMP.search(label)
        if match:
            name = re.sub(r"^\d+ unread messages? ", "", label[:match.start()], flags=re.I)
            yield name, sent_day(match[1], today), first
        else:
            yield "", None, first


def history(auto, main, today):
    """Date separators can be off screen even when their messages are visible."""
    day = None
    for node, depth in auto.WalkControl(main, maxDepth=7):
        if depth == 7 and node.ControlTypeName == "TextControl":
            parsed = sent_day(node.Name, today)
            if parsed:
                day = parsed
        if depth == 6 and node.ControlTypeName == "DataItemControl" and not node.IsOffscreen:
            text = " ".join(n.Name for n, _ in auto.WalkControl(node, maxDepth=12)
                            if n.ControlTypeName == "TextControl").strip() or node.Name.strip()
            yield day, " ".join(text.split())


def scroll_area(auto, parent, depth):
    for node, _ in auto.WalkControl(parent, maxDepth=depth):
        pattern = node.GetPattern(auto.PatternId.ScrollPattern)
        if pattern and pattern.VerticallyScrollable:
            return pattern


def step(pattern):
    size = pattern.VerticalViewSize
    return min(100, 80*size/max(1, 100-size))


@dataclass
class Scan:
    checked: int = 0
    partial: bool = False
    excerpts: dict = field(default_factory=dict)

    def collect(self, name, messages, today):
        recent = []
        older = False
        for day, text in messages:
            if not day or day > today:
                self.partial = True
            elif day < today - timedelta(days=1):
                older = True
            elif text:
                recent.append((day, text))
            else:
                self.partial = True
        if not recent and not older:
            self.partial = True
        for i, (day, text) in enumerate(recent):
            if NOTICE.search(text):
                for sent, line in recent[max(0,i-1):i+2]:
                    self.excerpts[sent, name, line[:800]] = None
        return older

    def evidence(self):
        lines = [f"Sent {sent.isoformat()} in {name}: {text}"
                 for sent, name, text in sorted(self.excerpts, key=lambda item:item[0], reverse=True)]
        data = "\n".join(lines)
        if len(data) > 18000:
            self.partial = True
            data = data[:18000].rsplit("\n",1)[0]
        return data


def header_matches(auto, main, name):
    # Group composers include a prefix, and announcement-only groups may
    # have no editor at all. Verify the chat info button in the header.
    top = main.BoundingRectangle.top
    for node, _ in islice(auto.WalkControl(main, maxDepth=6), 24):
        if (node.ControlTypeName == "ButtonControl" and not node.IsOffscreen
                and top <= node.BoundingRectangle.top < top+65):
            for prefix in ("Group info ", "Contact info "):
                if node.Name.startswith(prefix):
                    return wa.normalized(node.Name[len(prefix):]) == wa.normalized(name)
    return False


def read_chat(auto, root, name, node, scan, today, halt):
    wa.point_and_click(auto, root, node, halt)
    until = time.monotonic()+1.8
    while not halt():
        main = wa.chat_panel(auto, root)
        if main and header_matches(auto, main, name):
            break
        if time.monotonic() >= until:
            raise ValueError("Chat header changed.")
        time.sleep(.08)
    else:
        return
    area = scroll_area(auto, main, 3)
    if area and not halt() and area.VerticalScrollPercent < 99.9:
        area.SetScrollPercent(-1,100,waitTime=.15)
    # Overlap each viewport to account for partially visible messages.
    for page in range(12):
        if halt():
            break
        messages = list(history(auto, main, today))
        if not header_matches(auto, main, name):
            raise ValueError("Chat changed while reading.")
        if page == 0 and messages:
            scan.checked += 1
        if scan.collect(name, messages, today) or not area or area.VerticalScrollPercent <= .1:
            return
        before = area.VerticalScrollPercent
        if halt():
            break
        area.SetScrollPercent(-1, max(0,before-step(area)), waitTime=.12)
        if abs(before-area.VerticalScrollPercent) < .05:
            break
    scan.partial = True


def unfiltered(auto, root, halt):
    until = time.monotonic()+4
    while not halt():
        side = wa.sidebar(auto, root)
        box = wa.search_field(auto, side) if side else None
        if box:
            break
        if time.monotonic() >= until:
            raise ValueError("Open WhatsApp Chats and sign in.")
        time.sleep(.1)
    else:
        raise ValueError("WhatsApp is no longer in front.")
    if box.GetValuePattern().Value:
        clear = wa.clear_button(auto, side, box)
        if not clear:
            raise ValueError("Could not exit the current WhatsApp search.")
        wa.point_and_click(auto, root, clear, halt)
        time.sleep(.25)
        side = wa.sidebar(auto, root)
        box = wa.search_field(auto, side) if side else None
        if not box or box.GetValuePattern().Value:
            raise ValueError("Could not return to Chats.")
    for node, _ in auto.WalkControl(side, maxDepth=2):
        if node.ControlTypeName == "ButtonControl" and node.Name == "All":
            if "pressed=false" in node.AriaProperties:
                wa.point_and_click(auto, root, node, halt)
                time.sleep(.18)
            return
    raise ValueError("WhatsApp's All chats view is unavailable.")


def scan_chats(auto, root, today, halt):
    scan = Scan()
    try:
        return read_list(auto, root, today, halt, scan)
    except wa.StaleControl:
        if not scan.checked:
            raise ValueError("The WhatsApp chat list changed while reading.") from None
        scan.partial = True
        return scan


def read_list(auto, root, today, halt, scan):
    seen = set()
    unfiltered(auto, root, halt)
    for page in range(40):
        if halt():
            break
        side = wa.sidebar(auto, root)
        if not side:
            break
        area = scroll_area(auto, side, 1)
        if page == 0 and area and area.VerticalScrollPercent > .1 and not halt():
            area.SetScrollPercent(-1,0,waitTime=.18)
        visible = list(rows(auto, side, today))
        if not visible:
            break
        recent = False
        for name, day, node in visible:
            if halt():
                scan.partial = True
                return scan
            if not name or day is None:
                scan.partial = True
                continue
            if day < today-timedelta(days=1):
                continue
            recent = True
            try:
                key = (name, tuple(node.GetRuntimeId()))
                if key in seen:
                    continue
                seen.add(key)
                read_chat(auto, root, name, node, scan, today, halt)
            except (wa.StaleControl, ValueError):
                scan.partial = True
        if not area or area.VerticalScrollPercent >= 99.9 or (page and not recent):
            return scan
        before = area.VerticalScrollPercent
        if halt():
            break
        area.SetScrollPercent(-1, min(100,before+step(area)), waitTime=.15)
        if abs(before-area.VerticalScrollPercent) < .05:
            break
    scan.partial = True
    return scan


def recent_classes(stopped):
    import uiautomation as auto
    with auto.UIAutomationInitializerInThread():
        root = wa.existing_window(auto)
        root.SetFocus()
        deadline = time.monotonic()+75
        def halt():
            return (stopped() or time.monotonic() >= deadline or
                    not wa.belongs_to(auto.GetForegroundControl(), root))
        return scan_chats(auto, root, date.today(), halt)
