"""Local WhatsApp Desktop support. Never identify a recipient by screen coordinates."""
import os
import time

from core.pointer import move_to

try:
    from _ctypes import COMError as StaleControl
except ImportError:  # The parser and mocked tests also run outside Windows.
    class StaleControl(Exception):
        pass


class ChatNotReady(ValueError):
    """Recoverable only before message input starts."""


class ContactQuestion(ValueError):
    def __init__(self, reason, choices):
        super().__init__(reason)
        self.choices = choices


def closest_contacts(query, names):
    """Rank saved labels for a spoken clarification, never for automatic delivery."""
    from .agent.matching import similarity, words
    from difflib import SequenceMatcher
    import re

    def sounds(word):
        return re.sub(r"[aeiouh]", "", word.replace("ph", "f").replace("th", "t"))

    parts = words(query)
    if not parts:
        return []
    token = parts[0]
    scores = {}
    for name in names:
        if not name or len(name)>100 or not name.isprintable():
            continue
        score = similarity(query, name)
        for part in words(name):
            if len(token) >= 4 and part[:2] == token[:2] and len(sounds(token)) >= 2:
                phonetic = SequenceMatcher(None, sounds(token), sounds(part)).ratio()
                literal = SequenceMatcher(None, token, part).ratio()
                score = max(score, .65 * phonetic + .35 * literal)
        if score >= .64:
            scores[name] = score
    return sorted(scores, key=lambda n: (-scores[n], len(n), n))[:4]


def window(auto):
    for control in auto.GetRootControl().GetChildren():
        if control.Name == "WhatsApp" and control.ClassName in ("WinUIDesktopWin32WindowClass", "ApplicationFrameWindow", "Chrome_WidgetWin_1"):
            return control
    return None


def sidebar(auto, root):
    return next((node for node, _ in auto.WalkControl(root, maxDepth=24)
                 if node.AutomationId == "side"), None)


def search_field(auto, side):
    return next((node for node, _ in auto.WalkControl(side, maxDepth=6)
                 if node.ControlTypeName == "EditControl" and node.ClassName.startswith("html-input")), None)


def belongs_to(node, parent):
    expected = parent.GetRuntimeId()
    for _ in range(36):
        if not node:
            break
        if node.GetRuntimeId() == expected:
            return True
        node = node.GetParentControl()
    return False


def focused(auto, root, field):
    foreground = auto.GetForegroundControl()
    active = auto.GetFocusedControl()
    if not foreground or not active or not field.HasKeyboardFocus or not belongs_to(foreground, root):
        return False
    return (active.GetRuntimeId() == field.GetRuntimeId() or
            (active.ControlTypeName == "PaneControl" and active.ProcessId == root.ProcessId
             and belongs_to(active, root) and belongs_to(field, root)))


def point_and_click(auto, root, node, stopped=lambda:False):
    """Hit-test the live element after moving, including WinUI WebView hosts."""
    if stopped() or node.IsOffscreen:
        raise ValueError("The WhatsApp control is no longer visible.")
    rect = node.BoundingRectangle
    x, y = rect.xcenter(), rect.ycenter()
    move_to(x, y)
    hit = auto.ControlFromPoint(x, y)
    current = node.BoundingRectangle
    if (not hit or stopped() or not belongs_to(auto.GetForegroundControl(), root)
            or (x,y) != (current.xcenter(), current.ycenter())
            or not (belongs_to(hit, node) or
                    (hit.ControlTypeName == "DocumentControl" and belongs_to(hit, root)))):
        raise ValueError("WhatsApp moved or another window covers the control.")
    node.Click(simulateMove=False, waitTime=.065)


def focus_search(auto, root, field):
    point_and_click(auto, root, field)
    deadline = time.monotonic() + .55
    while not focused(auto, root, field):
        if time.monotonic() >= deadline:
            raise ValueError("WhatsApp search could not be focused.")
        time.sleep(.02)


def clear_button(auto, side, field):
    # The clear affordance has a generic name in some WebView builds. Limit
    # it to the one button immediately beside the verified search input.
    box = field.BoundingRectangle
    for node, _ in auto.WalkControl(side, maxDepth=6):
        if node.ControlTypeName != "ButtonControl" or node.Name not in (
                "End icon button", "Clear search", "Clear search text", "Clear"):
            continue
        bounds = node.BoundingRectangle
        if (not node.IsOffscreen and node.IsEnabled and 0 <= bounds.left-box.right <= 24
                and bounds.top <= box.ycenter() <= bounds.bottom):
            return node


def replace_search(auto, root, side, field, name):
    value = field.GetValuePattern()
    if normalized(value.Value) == normalized(name):
        return True
    if value.Value:
        if not focused(auto, root, field):
            raise ValueError("Focus left WhatsApp search.")
        auto.PressKey(0x11, waitTime=.02)
        try:
            auto.SendKey(0x41, waitTime=.02)
        finally:
            auto.ReleaseKey(0x11, waitTime=.02)
        if not focused(auto, root, field):
            raise ValueError("Focus left WhatsApp search.")
        auto.SendKey(8, waitTime=.02)
        deadline = time.monotonic() + .25
        while value.Value and time.monotonic() < deadline:
            time.sleep(.02)
        if value.Value:
            button = clear_button(auto, side, field)
            if button:
                point_and_click(auto, root, button)
            return False
    for char in name:
        if not focused(auto, root, field):
            raise ValueError("Focus left WhatsApp search.")
        for unit in utf16_units(char):
            auto.SendUnicodeChar(unit)
        time.sleep(.01)
    deadline = time.monotonic() + .45
    while normalized(value.Value) != normalized(name) and time.monotonic() < deadline:
        time.sleep(.025)
    return normalized(value.Value) == normalized(name)


def search(auto, root, side, name):
    # A WebView may rebuild its search input while clearing it. Reacquire
    # the field instead of continuing to type into a stale object.
    for attempt in range(3):
        if attempt:
            time.sleep(.09)
            side = sidebar(auto, root)
        field = search_field(auto, side) if side else None
        if not field:
            continue
        if not belongs_to(auto.GetForegroundControl(), root):
            root.SetFocus()
            root.SwitchToThisWindow(waitTime=.06)
        try:
            if (belongs_to(auto.GetForegroundControl(), root)
                    and normalized(field.GetValuePattern().Value) == normalized(name)):
                return side
            focus_search(auto, root, field)
            if replace_search(auto, root, side, field, name):
                return side
        except (ValueError, StaleControl):
            if attempt == 2:
                raise
    raise ValueError("Open WhatsApp Chats and check the search field. No message was sent.")


def normalized(text):
    return " ".join(text.casefold().split())


def chat_rows(auto, side, query):
    """Read only the title cell of chat rows, never message search hits."""
    chats = False
    for row, depth in auto.WalkControl(side, maxDepth=5):
        if row.ControlTypeName != "DataItemControl":
            continue
        first = row.GetFirstChildControl()
        if first is None:
            continue
        if first.ControlTypeName == "TextControl":
            if chats:
                break
            chats = row.Name == "Chats"
            continue
        if not chats or first.ControlTypeName != "DataItemControl":
            continue
        cell = next((n for n, _ in auto.WalkControl(first, maxDepth=4)
                     if n.ControlTypeName == "DataItemControl"), None)
        if not cell:
            continue
        title = cell.GetFirstChildControl()
        if not title:
            continue
        name = "".join(t.Name for t, _ in auto.WalkControl(title, maxDepth=3)
                       if t.ControlTypeName == "TextControl").strip()
        if normalized(name).startswith(normalized(query)):
            yield name, first


def locate(auto, root, query):
    deadline = time.monotonic() + 5
    side = sidebar(auto, root)
    while time.monotonic() < deadline and (not side or not search_field(auto, side)):
        time.sleep(.12)
        side = sidebar(auto, root)
    if not side:
        raise ValueError("Open WhatsApp Desktop, sign in and select Chats.")
    try:
        side = search(auto, root, side, query)
    except StaleControl:
        side = sidebar(auto, root)
        if not side:
            raise ValueError("Reopen Chats in WhatsApp Desktop.")
        side = search(auto, root, side, query)
    deadline = time.monotonic() + 2
    previous = None
    candidates = set()
    while time.monotonic() < deadline:
        try:
            all_rows = list(chat_rows(auto, side, ""))
            candidates.update(name for name, _ in all_rows)
            rows = [pair for pair in all_rows if normalized(pair[0]).startswith(normalized(query))]
            exact = [pair for pair in rows if normalized(pair[0]) == normalized(query)]
            matches = exact or rows
            visible = matches and matches[0][1].IsOffscreen is not True
            if normalized(search_field(auto, side).GetValuePattern().Value) != normalized(query):
                raise ValueError("WhatsApp search changed. Retry with the saved name.")
        except StaleControl:
            # The WebView replaces its results tree while the search is in flight.
            previous = None
            time.sleep(.06)
            side = sidebar(auto, root)
            if not side:
                raise ValueError("WhatsApp search closed.")
            continue
        if len(matches) > 1:
            raise ContactQuestion("Several chats match.", [name for name, _ in matches[:4]])
        # WhatsApp retains hidden results from the previous search while
        # refreshing its WebView. Wait for a visible row on two reads.
        if visible and previous == matches[0][0]:
            return matches[0]
        previous = matches[0][0] if visible else None
        time.sleep(0.065)
    raise ContactQuestion("No matching chat.", closest_contacts(query, candidates))


def existing_window(auto):
    root = window(auto)
    if not root:
        os.startfile("whatsapp://")
        deadline = time.monotonic() + 6
        while not root and time.monotonic() < deadline:
            time.sleep(.12)
            root = window(auto)
    if not root:
        raise ValueError("Open WhatsApp Desktop and sign in.")
    if root.IsMinimize():
        root.ShowWindow(9)
    return root


def recover_chat(strategy, stopped):
    """Restore WhatsApp UI only. Never type or send during this step."""
    import uiautomation as auto
    with auto.UIAutomationInitializerInThread():
        root = existing_window(auto)
        if stopped():
            return
        root.SetFocus()
        root.SwitchToThisWindow(waitTime=.08)
        if strategy == "refresh_search":
            side = sidebar(auto, root)
            field = search_field(auto, side) if side else None
            if not field or stopped():
                raise ChatNotReady("Search input unavailable.")
            focus_search(auto, root, field)
        elif strategy == "wait_ready":
            time.sleep(.45)
        elif strategy != "refocus":
            raise ValueError("Unsupported WhatsApp recovery.")


def suggest_contact(query, stopped):
    """Broaden a failed read-only search. Never open or send to a suggestion."""
    import uiautomation as auto
    tokens = [part for part in query.split() if len(part)>=3 and part.isalpha()]
    if not tokens:
        return []
    with auto.UIAutomationInitializerInThread():
        root = window(auto)
        if not root or stopped():
            return []
        side = sidebar(auto,root)
        if not side:
            return []
        names = set()
        for fragment in dict.fromkeys((tokens[0][:2],tokens[-1][-3:])):
            if stopped() or normalized(fragment)==normalized(query):
                continue
            side = search(auto,root,side,fragment)
            time.sleep(.25)
            try:
                names.update(name for name,_ in chat_rows(auto,side,"") if len(name)<=100)
            except StaleControl:
                continue
            choices = closest_contacts(query,names)
            if choices:
                return choices
    return []


def resolve_contact(query):
    import uiautomation as auto
    with auto.UIAutomationInitializerInThread():
        root = existing_window(auto)
        return locate(auto, root, query)[0]


def select_chat(auto, root, recipient, stopped):
    # Reuse the verified result instead of changing the search to the
    # expanded display name and clicking while the list is being rebuilt.
    try:
        side = sidebar(auto, root)
        rows = [(name, row) for name, row in chat_rows(auto, side, recipient)
                if name == recipient and not row.IsOffscreen] if side else []
    except StaleControl:
        rows = []
    name, row = rows[0] if len(rows) == 1 else locate(auto, root, recipient)
    if name != recipient or stopped() or row.IsOffscreen:
        raise ValueError("The selected chat changed or is no longer visible.")
    point_and_click(auto, root, row, stopped)
    time.sleep(.055)


def chat_panel(auto, root):
    # Skip the sidebar's message list by walking the common container first.
    side = sidebar(auto, root)
    if side:
        parent = side.GetParentControl()
        container = parent.GetParentControl() if parent else None
        if container:
            for node, _ in auto.WalkControl(container, maxDepth=2):
                if node.AutomationId == "main":
                    return node
    return next((n for n, _ in auto.WalkControl(root, maxDepth=25)
                 if n.AutomationId == "main"), None)


def active_editor(auto, root):
    """Read the conversation footer, never a highlighted search result."""
    main = chat_panel(auto, root)
    if main:
        body = main.GetLastChildControl()
        footer = body.GetLastChildControl() if body else None
        prefix = "Type a message to "
        for area in (footer, main):
            if area:
                for node, _ in auto.WalkControl(area, maxDepth=16):
                    if node.ControlTypeName == "EditControl" and not node.IsOffscreen:
                        label = node.Name.strip()
                        if label.casefold().startswith(prefix.casefold()):
                            return label[len(prefix):].strip(), node
    return "", None


def composer(auto, root, recipient):
    name, field = active_editor(auto, root)
    return field if normalized(name) == normalized(recipient) else None


def active_chat_name(auto, root):
    """A business chat can show a name while the editor exposes its phone number."""
    from itertools import islice
    name, field = active_editor(auto, root)
    if not name or not field:
        return ""
    main = chat_panel(auto, root)
    if not main:
        return ""
    top = main.BoundingRectangle.top
    label = ""
    for node, _ in islice(auto.WalkControl(main, maxDepth=6), 24):
        rect = node.BoundingRectangle
        if node.IsOffscreen or not top <= rect.top < top + 65:
            continue
        if node.ControlTypeName == "ButtonControl" and node.Name.startswith("Contact info "):
            label = node.Name.removeprefix("Contact info ").strip()
        if label and node.ControlTypeName == "TextControl" and node.Name.strip() == label:
            return label
    return name


def welcome_bounds(auto, root):
    """Prove that the landing panel is visible without using any sidebar text."""
    if chat_panel(auto, root):
        return None
    required = {"Send document", "Add contact", "Invite a friend"}
    buttons = {}
    for node, _ in auto.WalkControl(root, maxDepth=20):
        if node.ControlTypeName == "ButtonControl" and not node.IsOffscreen and node.Name in required:
            buttons[node.Name] = node.BoundingRectangle
            if len(buttons) == len(required):
                boxes = buttons.values()
                return min(b.left for b in boxes), min(b.top for b in boxes), max(b.right for b in boxes), max(b.bottom for b in boxes)


def read_current_chat(stopped):
    """Inspect an existing conversation without opening search or selecting a row."""
    import uiautomation as auto
    with auto.UIAutomationInitializerInThread():
        root = window(auto)
        if not root or stopped():
            raise ValueError("No open WhatsApp window.")
        if root.IsMinimize():
            root.ShowWindow(9)
        root.SetFocus()
        deadline = time.monotonic() + 2
        while not stopped() and time.monotonic() < deadline:
            name = active_chat_name(auto, root)
            if auto.GetForegroundWindow() == root.NativeWindowHandle:
                if name:
                    return name
                if welcome_bounds(auto, root):
                    return None
            time.sleep(.1)
        raise ValueError("No active WhatsApp composer.")


def ensure_chat(recipient, stopped, *, active_only=False, handle=None):
    import uiautomation as auto
    with auto.UIAutomationInitializerInThread():
        root = window(auto) if active_only else existing_window(auto)
        if not root or stopped() or root.IsMinimize() or (handle and root.NativeWindowHandle != handle):
            raise ValueError("The active chat is no longer available.")
        if auto.GetForegroundWindow() != root.NativeWindowHandle:
            root.SetFocus()
            if auto.GetForegroundWindow() != root.NativeWindowHandle:
                root.SwitchToThisWindow(waitTime=.12)
        if auto.GetForegroundWindow() != root.NativeWindowHandle:
            raise ChatNotReady("WhatsApp did not regain foreground focus.")
        if not composer(auto, root, recipient):
            if active_only:
                raise ValueError("The active chat changed.")
            select_chat(auto, root, recipient, stopped)
        deadline = time.monotonic() + 3
        retry = time.monotonic() + .85
        while not stopped() and time.monotonic() < deadline:
            if composer(auto, root, recipient) and auto.GetForegroundWindow() == root.NativeWindowHandle:
                return
            if not active_only and retry and time.monotonic() >= retry and not stopped():
                retry = None
                select_chat(auto, root, recipient, stopped)
            time.sleep(.08)
        raise ChatNotReady("The active composer did not match the verified chat.")


def draft_text(value):
    # Chromium exposes a trailing paragraph separator, even in an empty editor.
    return value.Value.removesuffix("\n")


def send_button(auto, field):
    area = field
    for _ in range(10):
        area = area.GetParentControl()
        if not area or area.AutomationId == "main":
            break
        buttons = [n for n, _ in auto.WalkControl(area, maxDepth=10)
                   if n.ControlTypeName == "ButtonControl" and n.Name == "Send" and n.IsEnabled]
        if buttons:
            return buttons[0] if len(buttons) == 1 else None
    return None


def invoke_send(button):
    button.GetInvokePattern().Invoke(waitTime=.05)


def message_rows(auto, root):
    panel = chat_panel(auto, root)
    if not panel:
        raise ValueError("Chat panel unavailable.")
    return [n for n, _ in auto.WalkControl(panel, maxDepth=6)
            if n.ControlTypeName == "DataItemControl"]


def outgoing_status(auto, row, body):
    outgoing = exact = False
    status = None
    for node, _ in auto.WalkControl(row, maxDepth=12):
        if node.ControlTypeName == "TextControl":
            exact |= node.Name == body
        elif node.ControlTypeName == "GroupControl":
            label = node.Name.strip().casefold()
            outgoing |= label == "you:"
            if label in ("sent", "delivered", "read"):
                status = label
    return status if outgoing and exact else None


def check_receipt(auto, root, recipient, body, before, seconds=5):
    """Read-only verification. Never click or re-submit after an uncertain send."""
    deadline = time.monotonic() + seconds
    sent = None
    while True:
        try:
            rows = message_rows(auto, root)
            if rows:
                newest = rows[-1]
                if tuple(newest.GetRuntimeId()) not in before and not newest.IsOffscreen:
                    status = outgoing_status(auto, newest, body)
                    if status and composer(auto, root, recipient):
                        if status in ("read", "delivered"):
                            return status
                        sent = status
        except (StaleControl, ValueError):
            pass
        if time.monotonic() >= deadline:
            return sent
        time.sleep(.16)


def submit_message(recipient, body, stopped, *, active_only=False, handle=None):
    """Submit only a verified recipient and an exact draft. Do not use a global Enter to send."""
    import uiautomation as auto
    from .agent.registry import ToolError

    with auto.UIAutomationInitializerInThread():
        root = window(auto) if active_only else existing_window(auto)
        if not root or (handle and root.NativeWindowHandle != handle):
            raise ValueError("The active WhatsApp window changed.")
        try:
            field = composer(auto, root, recipient)
            if not field or not belongs_to(auto.GetForegroundControl(), root):
                if active_only:
                    raise ValueError("The active chat changed.")
                select_chat(auto, root, recipient, stopped)
                deadline = time.monotonic() + 2
                while True:
                    field = composer(auto, root, recipient)
                    if field:
                        break
                    if time.monotonic() >= deadline or stopped():
                        raise ChatNotReady("The active composer did not match the verified chat.")
                    time.sleep(.06)
            point_and_click(auto, root, field, stopped)
            value = field.GetValuePattern()
            if not focused(auto, root, field) or stopped():
                raise ChatNotReady("Composer lost focus before typing.")
        except (ValueError, StaleControl) as exc:
            raise ChatNotReady(str(exc) if isinstance(exc, ValueError) else "Stale WhatsApp control.") from None
        if draft_text(value):
            raise ValueError("Existing draft protected.")
        # Literal characters only, never interpret user content as hotkeys.
        for index, char in enumerate(body):
            if not focused(auto, root, field) or (index % 24 == 0 and stopped()):
                raise ValueError("Focus changed. Check the unsent draft.")
            for unit in utf16_units(char):
                auto.SendUnicodeChar(unit)
            time.sleep(.015)
        deadline = time.monotonic() + 2
        while draft_text(value) != body and time.monotonic() < deadline:
            time.sleep(.025)
        if draft_text(value) != body:
            raise ValueError("The draft did not match the requested text. Nothing sent.")
        before = {tuple(row.GetRuntimeId()) for row in message_rows(auto, root)}
        button = send_button(auto, field)
        if (not button or not focused(auto, root, field) or draft_text(value) != body
                or normalized(field.Name) != normalized("Type a message to " + recipient) or stopped()):
            raise ValueError("Could not confirm the Send button, recipient and draft. Nothing sent.")
        try:
            invoke_send(button)
        except Exception:
            # Even if the UIA call failed, WhatsApp may have accepted it.
            pass
        try:
            status = check_receipt(auto, root, recipient, body, before)
            if status:
                return status
        except Exception:
            pass
        raise ToolError("No verified outgoing message status. Do not retry automatically.",
                        "ambiguous", ambiguous=True)


def utf16_units(char):
    raw = char.encode("utf-16-le")
    return (chr(int.from_bytes(raw[i:i+2], "little")) for i in range(0, len(raw), 2))


def visible_attachment(auto, main, recipient, filename):
    """Only consider a unique visible document control under the matched chat."""
    from itertools import islice
    header = next((n for n, _ in auto.WalkControl(main, maxDepth=5)
                   if n.ClassName == "html-header"), None)
    if not header or not any(normalized(n.Name) == normalized(recipient)
                             for n, _ in auto.WalkControl(header, maxDepth=9)):
        return None
    from .agent.matching import ranked, TargetChoices
    matches, names = [], []
    for node, _ in islice(auto.WalkControl(main, maxDepth=20), 500):
        if node.ControlTypeName != "ButtonControl" or node.IsOffscreen or not node.IsEnabled:
            continue
        name = node.Name.strip().removeprefix("Open ")
        if normalized(name) == normalized(filename):
            matches.append(node)
        elif len(name)<=150 and not any(c in name for c in '/\\:*?"<>|'):
            names.append(name)
    if not matches:
        suggestions = ranked(filename, names, strict=True)
        if suggestions:
            raise TargetChoices("document", suggestions)
    if len(matches) > 1:
        raise ValueError("Several documents have this name. Select one manually.")
    return matches[0] if matches else None


def open_attachment(recipient, filename, stopped):
    import uiautomation as auto
    with auto.UIAutomationInitializerInThread():
        root = existing_window(auto)
        select_chat(auto, root, recipient, stopped)
        deadline = time.monotonic() + 3
        while not stopped() and time.monotonic() < deadline:
            main = next((n for n, _ in auto.WalkControl(root, maxDepth=25)
                         if n.AutomationId == "main"), None)
            button = visible_attachment(auto, main, recipient, filename) if main else None
            if button:
                invoke = button.GetInvokePattern()
                if not invoke or stopped() or auto.GetForegroundWindow() != root.NativeWindowHandle:
                    raise ValueError("Cannot safely open the selected document.")
                invoke.Invoke(waitTime=.05)
                return
            time.sleep(.1)
        raise ValueError("No unique visible document button in the verified chat. Scroll to the file and retry.")
