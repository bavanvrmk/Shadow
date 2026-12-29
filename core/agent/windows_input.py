"""Execute one model-selected operation against a bound, foreground Windows window."""
import re
import os
import unicodedata
import subprocess
import shutil
import time
import threading
from itertools import islice

from .registry import Result, ToolError
from .matching import TargetChoices, ranked
from core.pointer import move_to


def clean(value):
    plain = "".join(c for c in value if unicodedata.category(c) != "Cf")
    return " ".join(plain.replace("&", "").casefold().split())


def fail(message):
    raise ToolError(message, "unavailable")


def result(summary, screen, **evidence):
    return Result(summary, data={"screen":screen}, evidence=[{"check":summary, **evidence}])


def wait_for(probe, seconds):
    deadline = time.monotonic() + seconds
    while True:
        observed = probe()
        if observed or time.monotonic() >= deadline:
            return observed
        time.sleep(.045)


# Window titles include document names and browser profiles, and can be localized.
_PROCESSES = {
    "microsoft edge": "msedge", "google chrome": "chrome", "firefox": "firefox",
    "file explorer":"explorer", "windows explorer":"explorer", "explorer":"explorer",
    "brave": "brave", "paint": "mspaint", "notepad": "notepad",
    "spotify": "spotify", "calculator": "calculatorapp", "whatsapp": "whatsapp", "visual studio code": "code",
    "microsoft word": "winword", "microsoft excel": "excel", "microsoft powerpoint": "powerpnt",
}


def process_name(pid):
    if os.name != "nt" or not isinstance(pid, int):
        return ""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = wintypes.HANDLE
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        path = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(path))
        if kernel.QueryFullProcessImageNameW(wintypes.HANDLE(handle), 0, path, ctypes.byref(size)):
            return os.path.basename(path.value).casefold().removesuffix(".exe")
        return ""
    finally:
        kernel.CloseHandle(wintypes.HANDLE(handle))


def match_window(auto, app):
    needle = clean(app).removesuffix(".exe")
    process = _PROCESSES.get(needle)
    if process == "explorer":
        active = auto.GetForegroundWindow()
        if active:
            front = auto.ControlFromHandle(active)
            if front and front.ClassName in ("CabinetWClass", "ExploreWClass") and process_name(front.ProcessId) == "explorer":
                return front
    candidates = []
    names = {}
    for win in auto.GetRootControl().GetChildren():
        if process == "explorer":
            if win.ClassName in ("CabinetWClass", "ExploreWClass") and process_name(win.ProcessId) == "explorer":
                candidates.append(win)
            continue
        title = clean(win.Name)
        if not title or not win.NativeWindowHandle:
            continue
        title_match = (title == needle or title.endswith(" - " + needle)
                       or title.startswith(needle + " - ") or title.endswith(" — " + needle))
        if process or (win.ControlTypeName == "WindowControl" and not title_match):
            if win.ProcessId not in names:
                names[win.ProcessId] = process_name(win.ProcessId)
            actual = names[win.ProcessId]
            if actual and actual == (process or needle) and win.ControlTypeName == "WindowControl":
                if process in ("msedge","chrome","brave") and win.ClassName != "Chrome_WidgetWin_1":
                    continue
            elif not title_match or (process and actual and actual not in (process,"applicationframehost",process+".root")):
                continue
        elif not title_match:
            continue
        candidates.append(win)
    if len(candidates) > 1:
        active = auto.GetForegroundWindow()
        visible = [w for w in candidates if not w.IsMinimize() and not w.IsOffscreen]
        front = next((w for w in visible if w.NativeWindowHandle == active), None)
        if front:
            return front
        if len(visible) == 1:
            return visible[0]
        if process in ("msedge", "chrome", "firefox", "brave") and visible:
            # Top-level UIA siblings are enumerated in desktop stacking order.
            return visible[0]
        if process == "explorer":
            return (visible or candidates)[0]
        fail(f"More than one {app} window. Specify a unique window title.")
    return candidates[0] if candidates else None


def recover_window(auto, app, method, stopped):
    """Use a different Windows surface without launching a second instance."""
    import ctypes
    from ctypes import wintypes
    user = ctypes.windll.user32
    if stopped():
        fail("Task stopped.")
    if method == "taskbar":
        bar = user.FindWindowW("Shell_TrayWnd", None)
        matches = []
        if bar:
            for node,_ in auto.WalkControl(auto.ControlFromHandle(bar),maxDepth=16):
                if (node.ControlTypeName == "ButtonControl" and not node.IsOffscreen
                        and clean(node.Name.split(",")[0]) == clean(app)
                        and "running" in clean(node.Name)):
                    matches.append(node)
        if len(matches) != 1:
            raise ToolError("No unique running button on the taskbar.", "window_recovery")
        button = matches[0]
        rect = button.BoundingRectangle
        move_to(rect.xcenter(),rect.ycenter())
        hit = auto.ControlFromPoint(rect.xcenter(),rect.ycenter())
        if stopped() or not hit or hit.GetRuntimeId() != button.GetRuntimeId():
            raise ToolError("Taskbar item moved. Nothing clicked.", "window_recovery")
        button.Click(simulateMove=False,waitTime=.15)
    else:
        handles = []
        expected = _PROCESSES.get(clean(app),clean(app).removesuffix(".exe"))
        @ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
        def collect(hwnd, _):
            if user.IsWindowVisible(hwnd) and user.GetWindowTextLengthW(hwnd):
                pid = wintypes.DWORD()
                user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
                if process_name(pid.value) == expected:
                    handles.append(hwnd)
            return True
        user.EnumWindows(collect,0)
        if len(handles) != 1 or stopped():
            raise ToolError("No unique native window to restore.", "window_recovery")
        handle = handles[0]
        if user.IsIconic(handle):
            user.ShowWindow(handle,9)
        user.SetForegroundWindow(handle)
    return activate(auto,app,False,stopped)


def nearby_windows(auto, target):
    candidates = []
    for win in auto.GetRootControl().GetChildren():
        if win.ControlTypeName != "WindowControl" or not win.NativeWindowHandle:
            continue
        process = process_name(win.ProcessId)
        if process in ("cmd","powershell","pwsh","windowsterminal","regedit","taskmgr"):
            continue
        title = win.Name.strip()
        if title and len(title)<=100 and not re.search(r"[:/@\\]|password|credential", title, re.I):
            candidates.append(title)
        if process and clean(title)!=process:
            candidates.append(process)
    return ranked(target,candidates)


def activate(auto, app, launch, stopped, *, explorer_handle=None):
    from core.windows_launcher import _BUILTIN_APPS, _APP_ALIASES, list_start_apps
    if (len(app)>100 or re.search(r"[:/\\\r\n]",app) or
            re.search(r"(?i)\b(cmd|powershell|pwsh|terminal|command prompt|run|regedit|credential|password|security|task manager)\b",app)):
        fail("Use a regular desktop application, not a shell or system prompt.")
    key = clean(app)
    alias = _APP_ALIASES.get(key,app).removesuffix(".exe")
    name = app if key in _BUILTIN_APPS else alias
    name = {"calc":"Calculator", "notes":"Notepad", "mspaint":"Paint", "msedge":"Microsoft Edge",
            "calculatorapp":"Calculator", "winword":"Microsoft Word","excel":"Microsoft Excel",
            "powerpnt":"Microsoft PowerPoint"}.get(clean(name), name)
    if explorer_handle:
        win = auto.ControlFromHandle(explorer_handle)
        if (key != "file explorer" or not win or win.NativeWindowHandle != explorer_handle
                or win.ClassName not in ("CabinetWClass", "ExploreWClass") or process_name(win.ProcessId) != "explorer"):
            fail("The original File Explorer window is no longer available.")
    else:
        win = match_window(auto, name)
    existing = bool(win)
    if not win and not launch:
        choices = nearby_windows(auto, name)
        if choices:
            raise TargetChoices("window", choices)
        raise ToolError(f"No open window for {app}.", "observe")
    if not win and launch:
        binary = _BUILTIN_APPS.get(key) or _BUILTIN_APPS.get(clean(name))
        if binary:
            if not stopped():
                path = shutil.which(binary)
                if not path:
                    fail(f"Windows could not find {name}.")
                subprocess.Popen([path, "shell:MyComputerFolder"] if binary == "explorer.exe" else [path])
        else:
            installed = list_start_apps()
            entries = [(n,i) for n,i in installed if clean(n) in (key,clean(alias),clean(name))]
            if len(entries)!=1:
                choices = nearby_windows(auto, name)
                if choices:
                    raise TargetChoices("window", choices)
                names = [n for n,_ in installed] + list(_BUILTIN_APPS) + list(_APP_ALIASES)
                unique = {}
                for option in names:
                    unique.setdefault(clean(option),option)
                choices = ranked(name,unique.values())
                if choices:
                    raise TargetChoices("application", choices)
                raise ToolError(f"No unique installed application named {app}. Inspect available apps or correct its name.", "observe")
            name, app_id = entries[0]
            if not stopped():
                subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + app_id])
        def launched_window():
            if stopped():
                fail("Task stopped.")
            return match_window(auto, name)
        win = wait_for(launched_window, 7)
    if not win:
        raise ToolError(f"{name} launched but its window is not ready.", "window_recovery")
    if win.IsMinimize():
        win.ShowWindow(9, waitTime=.04)
    handle = win.NativeWindowHandle
    if auto.GetForegroundWindow()!=handle:
        win.SetFocus()
        if not wait_for(lambda: auto.GetForegroundWindow()==handle,.2):
            win.SwitchToThisWindow(waitTime=.05)
    if not wait_for(lambda: auto.GetForegroundWindow()==handle, 1.2):
        raise ToolError(f"Windows did not focus {name}. No input issued.", "window_recovery")
    return result(f"Focused {name}", {"app":name, "handle":handle, "pid":win.ProcessId, "existing":existing}, handle=handle)


def bound(auto, screen, stopped):
    handle = screen.get("handle")
    if stopped() or not handle or auto.GetForegroundWindow()!=handle:
        fail("Task stopped or the foreground window changed. No further input issued.")
    win = auto.ControlFromHandle(handle)
    if not win or win.ProcessId != screen["pid"]:
        fail("The target process changed. Select the application again.")
    return win


def navigate_folder(auto, screen, target, stopped):
    import win32com.client
    handle = screen["handle"]
    def check():
        if bound(auto, screen, stopped).ClassName not in ("CabinetWClass", "ExploreWClass"):
            fail("Expected File Explorer.")
    check()
    shell = win32com.client.Dispatch("Shell.Application")
    names = {"documents":"Personal", "music":"My Music", "pictures":"My Pictures", "videos":"My Video"}
    destination = shell.NameSpace("shell:" + names.get(target.casefold(), target.title()))
    if not destination:
        fail("Windows could not resolve the known folder.")
    path = destination.Self.Path
    def current():
        matches = [w for w in shell.Windows() if int(w.HWND) == handle]
        return matches[0] if len(matches) == 1 else None
    window = wait_for(current, 1)
    if not window:
        fail("Could not identify a unique Explorer tab.")
    check()
    window.Navigate2(path)
    def arrived():
        check()
        return not window.Busy and os.path.normcase(window.Document.Folder.Self.Path) == os.path.normcase(path)
    if not wait_for(arrived, 2):
        fail("Explorer did not confirm the destination.")
    return result("Opened " + target.title(), dict(screen, folder=target.title()), handle=handle)


def controls(auto, win):
    for node, _ in islice(auto.WalkControl(win,maxDepth=24), 420):
        kind = node.ControlTypeName.removesuffix("Control")
        if kind in ("Pane","Group","Window","Document","Image","Custom","TitleBar") or node.IsOffscreen or node.IsPassword:
            continue
        name = node.Name.strip()
        if name and len(name)<=180:
            yield node, kind, name


def labels(auto, win):
    # No document bodies, editable values, account labels or chat list items.
    allowed = {"Button","RadioButton","MenuItem","TabItem","CheckBox","ComboBox","SplitButton","Hyperlink"}
    visible = {}
    for node,kind,name in controls(auto,win):
        if kind not in allowed or len(name) >= 55 or re.search(r"(?i)@|signed in|account|profile|password|https?://", name):
            continue
        if kind == "Button" and name in ("Play","Pause","Previous","Next","Resume"):
            parent = node.GetParentControl()
            if parent and parent.ControlTypeName == "GroupControl" and parent.Name == "Player controls":
                name = parent.Name + " > " + name
        visible[f"{kind}: {name}"] = None
    return sorted(visible, key=lambda key: " > " not in key)[:85]


def reveal_exact(auto, win, target, screen, stopped):
    """Ask an off-screen control to scroll into view, without selecting it."""
    role, group, needle = split_label(target)
    found = None
    for node,_ in islice(auto.WalkControl(win,maxDepth=26),800):
        if (node.ControlTypeName not in ("ListItemControl","DataItemControl","TreeItemControl","ButtonControl","TabItemControl")
                or not node.IsOffscreen or node.IsPassword or not node.IsEnabled
                or clean(node.Name)!=needle or (role and node.ControlTypeName[:-7].lower()!=role)
                or (group and clean(node.GetParentControl().Name)!=group)):
            continue
        if found is not None:
            return False
        found = node
    if found is None:
        return False
    pattern = found.GetPattern(auto.PatternId.ScrollItemPattern)
    if not pattern:
        return False
    bound(auto,screen,stopped)
    pattern.ScrollIntoView()
    return True


def near_controls(auto, win, target, op):
    """Rank actionable labels, retaining role and parent for the exact retry."""
    role, group, query = split_label(target)
    if len(query)<3 or not any(ch.isalpha() for ch in query):
        return []
    candidates = {}
    for node,kind,name in controls(auto,win):
        if (kind not in {"Button","RadioButton","MenuItem","TabItem","CheckBox","ComboBox",
                         "SplitButton","Hyperlink","ListItem","TreeItem","DataItem","Edit"}
                or not node.IsEnabled or (role and role!=kind.lower())
                or re.search(r"(?i)@|signed in|account|profile|password|https?://", name)):
            continue
        parent = node.GetParentControl()
        context = parent.Name.strip() if parent and parent.ControlTypeName=="GroupControl" else ""
        if op!="move" and re.search(r"(?i)\.(exe|com|cmd|msi|lnk|bat|ps1|vbs|js|scr|reg|url)$",name):
            continue
        if group and clean(context) != group:
            continue
        if len(context)>45 or re.search(r"[@:/]|password",context,re.I):
            context = ""
        label = (context+" > " if context else "") + name
        candidates.setdefault(name,[]).append(kind+": "+label)
    options = []
    for name in ranked(query,candidates.keys()):
        items = candidates[name]
        options.extend(item for item in items if items.count(item)==1)
    return options[:5]


def split_label(target):
    needle = clean(target)
    role = ""
    if re.match(r"^(?:button|radiobutton|menuitem|tabitem|checkbox|text|combobox|splitbutton|hyperlink|listitem|treeitem|dataitem|edit):",needle):
        role, needle = (s.strip() for s in needle.split(":",1))
    group, _, needle = needle.rpartition(" > ")
    return role, group, needle


def locate(auto, win, target, check=False):
    role, group, needle = split_label(target)
    hits = []
    for node,kind,name in controls(auto,win):
        label = clean(name)
        if group and label == needle and clean(node.GetParentControl().Name) != group:
            continue
        if check and (not role or role==kind.lower()) and (label == needle or label == "display is " + needle):
            return node
        if not check and (not role or role==kind.lower()) and needle==label and node.IsEnabled:
            hits.append((kind,node))
    primary = [item for kind,item in hits if kind in ("Button","RadioButton","TabItem","CheckBox","SplitButton")]
    buttons = [item for kind,item in hits if kind in ("MenuItem","ListItem","Hyperlink")]
    choices = primary or buttons or [item for _,item in hits]
    return choices[0] if len(choices)==1 else None


def editor_text(auto, node):
    pattern = node.GetPattern(auto.PatternId.ValuePattern)
    if pattern:
        return pattern.Value
    pattern = node.GetPattern(auto.PatternId.TextPattern)
    if pattern:
        return pattern.DocumentRange.GetText(-1)
    return None


def _lines(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _paste_document(auto, field, text, check_editor):
    """TextPattern-only editors cannot use SetValue. Preserve plain clipboard data."""
    import win32clipboard as clip
    import pyautogui
    clip.OpenClipboard()
    try:
        fmt = clip.EnumClipboardFormats(0)
        while fmt:
            if fmt not in (1, 7, 13, 16):
                fail("Clipboard contains rich data. Use an editor with direct text entry.")
            fmt = clip.EnumClipboardFormats(fmt)
        previous = clip.GetClipboardData(13) if clip.IsClipboardFormatAvailable(13) else None
        clip.EmptyClipboard()
        clip.SetClipboardText(text.replace("\n","\r\n"),13)
        sequence = clip.GetClipboardSequenceNumber()
    finally:
        clip.CloseClipboard()
    try:
        check_editor()
        if clip.GetClipboardSequenceNumber()!=sequence:
            fail("The clipboard changed. No paste issued.")
        pyautogui.hotkey("ctrl","v",interval=.01,_pause=False)
        wait_for(lambda: text in _lines(editor_text(auto,field) or ""), 1.2)
    finally:
        clip.OpenClipboard()
        try:
            if clip.GetClipboardSequenceNumber()==sequence:
                clip.EmptyClipboard()
                if previous is not None:
                    clip.SetClipboardText(previous,13)
        finally:
            clip.CloseClipboard()


def type_literal(auto, win, screen, text, stopped):
    from core.whatsapp_desktop import utf16_units
    def editable():
        node = auto.GetFocusedControl()
        if node and node.IsPassword:
            fail("Sign in directly in the app, then continue. Never put your password in Shadow.")
        if node and node.ControlTypeName in ("EditControl","DocumentControl"):
            return node
    field = wait_for(editable, 1.5)
    if not field or not field.HasKeyboardFocus:
        fail("Focus a text editor in the selected application.")
    if any(ord(c) < 32 and c not in "\r\n\t" for c in text):
        fail("Unsupported control character in text.")
    multiline = any(c in text for c in "\r\n\t")
    before = editor_text(auto,field)
    if before is None:
        fail("Cannot verify text in this editor.")
    bound(auto,screen,stopped)
    value = field.GetPattern(auto.PatternId.ValuePattern)
    bulk = multiline or (not before and value and not value.IsReadOnly and
                         (len(text)>60 or field.ClassName.startswith("RichEdit")))
    if bulk:
        from core.whatsapp_desktop import belongs_to
        if field.ProcessId != screen["pid"] and not belongs_to(field, win):
            fail("The editor is outside the target application.")
        if field.ClassName.startswith("html-input") and multiline:
            fail("Select a multiline editor instead of a single-line field.")
        if before not in ("", "\r", "\r\n") or (value and (value.IsReadOnly or before)):
            fail("Select a blank writable editor. Existing work was left untouched.")
        text = _lines(text)
        def check_editor():
            bound(auto, screen, stopped)
            if not field.HasKeyboardFocus or field.IsPassword or editor_text(auto, field) != before:
                fail("The document changed before insertion.")
        check_editor()
        if value:
            try:
                value.SetValue(text.replace("\n", "\r\n"), waitTime=.025)
            except Exception as exc:
                raise ToolError("Check the draft before retrying.", "ambiguous", True) from exc
        elif field.ControlTypeName == "DocumentControl":
            try:
                _paste_document(auto, field, text, check_editor)
            except ToolError:
                raise
            except Exception as exc:
                raise ToolError("Check the draft before retrying.", "ambiguous", True) from exc
        else:
            fail("This editor does not expose a writable document.")
    else:
        for i, char in enumerate(text):
            if i%8==0:
                bound(auto,screen,stopped)
                if not field.HasKeyboardFocus:
                    fail("The editor lost focus. Check the partial draft.")
            for unit in utf16_units(char):
                auto.SendUnicodeChar(unit)
            time.sleep(.015)
    def observed():
        after = editor_text(auto,field)
        if bulk:
            return after is not None and _lines(after) in (text, text + _lines(before))
        return after is not None and text in after and after!=before
    if not wait_for(observed,1.5):
        raise ToolError("Could not verify the edited text. Inspect the field before retrying.", "ambiguous", True)
    return result(f"Verified {len(text)} typed characters in {screen['app']}",screen,characters=len(text),exact_insert=bool(bulk))


def existing_tab(auto, query, stopped):
    """Prefer one matching open tab over guessing a private domain."""
    from .vision import BROWSERS, browser_screen
    from urllib.parse import urlsplit
    current = browser_screen(auto)
    if current and clean(query).isalnum():
        front = bound(auto,current,stopped)
        for node, _ in islice(auto.WalkControl(front,maxDepth=15),350):
            if node.ControlTypeName != "DocumentControl" or node.IsOffscreen:
                continue
            location = urlsplit(editor_text(auto,node) or "")
            if (location.scheme == "https" and location.hostname
                    and location.hostname.split(".")[0] == clean(query)
                    and clean(query) in clean(node.Name).split()):
                return result("Already open: "+node.Name[:120],current,host=location.hostname)
    matches = []
    for win in auto.GetRootControl().GetChildren():
        if win.ControlTypeName != "WindowControl" or not win.Name or win.IsMinimize() or process_name(win.ProcessId) not in BROWSERS:
            continue
        for node, _ in islice(auto.WalkControl(win, maxDepth=12), 240):
            if node.ControlTypeName=="TabItemControl" and not node.IsOffscreen and clean(node.Name)==clean(query):
                matches.append((win,node))
    if len(matches) != 1 or stopped():
        return None
    win, node = matches[0]
    win.SwitchToThisWindow(waitTime=.12)
    screen = dict(handle=win.NativeWindowHandle, pid=win.ProcessId, app=process_name(win.ProcessId))
    bound(auto, screen, stopped)
    if clean(node.Name) == clean(query):
        node.GetSelectionItemPattern().Select()
        return result("Selected matching browser tab",screen,tab=query)


def search_results(auto, win, query):
    """Read result links from the current Google document, excluding browser chrome."""
    from urllib.parse import parse_qs, urlsplit
    document = None
    for node, _ in islice(auto.WalkControl(win,maxDepth=14),350):
        if node.ControlTypeName != "DocumentControl" or node.IsOffscreen:
            continue
        value = editor_text(auto,node)
        url = urlsplit(value or "")
        if (url.hostname in ("google.com","www.google.com") and url.path == "/search"
                and parse_qs(url.query).get("q") == [query]):
            document = node
            break
    links = {}
    if document:
        for node, _ in islice(auto.WalkControl(document,maxDepth=22),340):
            if node.ControlTypeName != "HyperlinkControl" or node.IsOffscreen:
                continue
            url = editor_text(auto,node)
            if not url or not url.startswith("https://"):
                continue
            host = urlsplit(url).hostname
            if not host or host == "google.com" or host.endswith(".google.com"):
                continue
            label = node.Name.split("https://")[0].strip()
            if not label or url in [item["url"] for item in links.values()]:
                continue
            links[str(len(links)+1)] = dict(title=label[:140],host=host,url=url)
            if len(links) == 6:
                break
    return links


def validate_browser_destination(address, query):
    """Browser navigation only. Backend research fetches remain public-only."""
    import ipaddress
    import socket
    from urllib.parse import urlsplit
    from .research import public_address
    parsed = urlsplit(address)
    host = parsed.hostname or ""
    if not (clean(query) == "intranet" and host.startswith("intranet.") and host.count(".") >= 2
            and parsed.scheme == "https" and parsed.port in (None,443)
            and parsed.username is None and parsed.password is None):
        public_address(address)
        return
    # A named campus intranet can legitimately use RFC 1918. Never accept
    # loopback, link-local, metadata endpoints or special-use addresses.
    networks = [ipaddress.ip_network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")]
    addresses = socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
    if not addresses:
        fail("The intranet is unavailable.")
    for entry in addresses:
        ip = ipaddress.ip_address(entry[4][0])
        if ip.is_multicast or not (ip.is_global or any(ip in network for network in networks)):
            fail("Invalid intranet destination.")


def open_result(auto, win, screen, target, stopped):
    from urllib.parse import urlsplit
    selected = screen.get("links",{}).get(target)
    if not selected or selected not in search_results(auto,win,screen["query"]).values():
        fail("The selected result changed.")
    address = selected["url"]
    validate_browser_destination(address, screen["query"])
    # The browser may expose one large hyperlink including non-clickable
    # whitespace. Navigate to its revalidated address using the default browser.
    import webbrowser
    bound(auto,screen,stopped)
    if not webbrowser.open(address):
        fail("Browser did not accept the verified result.")
    def loaded():
        from .vision import browser_screen
        if stopped():
            fail("Stopped before verifying the page.")
        current = browser_screen(auto)
        if not current:
            return
        front = bound(auto,current,stopped)
        for node, _ in islice(auto.WalkControl(front,maxDepth=15),350):
            if node.ControlTypeName == "DocumentControl" and not node.IsOffscreen:
                location = urlsplit(editor_text(auto,node) or "")
                if location.scheme == "https" and location.hostname == selected["host"]:
                    screen.update(current)
                    return node.Name
    title = wait_for(loaded,18)
    if not title:
        fail("Could not verify destination.")
    screen.pop("links",None)
    screen.pop("query",None)
    return result("Opened "+title[:120],screen,host=selected["host"])


def perform(auto, state, args, stopped):
    import pyautogui as mouse
    op, target = args["op"], args["target"]
    if stopped():
        fail("Task stopped.")
    if op in ("taskbar","restore"):
        return recover_window(auto,target,op,stopped)
    if op in ("open","focus"):
        if state.get("folder_origin") and not state.get("screen", {}).get("handle"):
            return activate(auto, target, False, stopped, explorer_handle=state["folder_origin"])
        return activate(auto,target,op=="open",stopped)
    if op == "click" and state.get("screen", {}).get("app","").casefold() in ("file explorer","windows explorer","explorer"):
        from .navigation import FOLDERS
        if target.casefold() in FOLDERS:
            return navigate_folder(auto, state["screen"], target, stopped)
    if op in ("url","web_search"):
        from .research import public_address
        import webbrowser
        from urllib.parse import urlencode
        from .vision import browser_screen
        if op == "web_search":
            if re.search(r"\b(open|visit|go to|show)\b", state["objective"], re.I):
                from .vision import BROWSERS
                origin = state.get("origin",{}).get("app","")
                if _PROCESSES.get(origin,origin) in BROWSERS and not browser_screen(auto):
                    try:
                        activate(auto,origin,False,stopped)
                    except ToolError:
                        if stopped():
                            raise
                tab = existing_tab(auto, target, stopped)
                if tab:
                    return tab
            current = browser_screen(auto)
            if current:
                links = search_results(auto,bound(auto,current,stopped),target)
                if links:
                    return result("Search results for "+target,dict(current,query=target,links=links),count=len(links))
            target = "https://www.google.com/search?" + urlencode({"q":target})
        public_address(target)
        if stopped() or not webbrowser.open(target):
            fail("Default browser did not accept the URL.")
        browser = wait_for(lambda: browser_screen(auto), 4)
        if not browser:
            fail("No foreground browser to verify.")
        time.sleep(.35)
        if op == "web_search":
            query = args["target"]
            win = bound(auto,browser,stopped)
            browser["query"] = query
            browser["links"] = wait_for(lambda: search_results(auto,win,query), 5) or {}
            bound(auto,browser,stopped)
            return result("Search results for "+query,browser,count=len(browser["links"]))
        return result("Browser navigation requested. Verify the page.",browser,url=target)
    screen = dict(state.get("screen",{}))
    # Reviewing an action in the dashboard changes foreground focus.
    if (state.get("current") or {}).get("tool") == "review_input" and screen.get("handle"):
        previous = auto.ControlFromHandle(screen["handle"])
        if not previous or previous.ProcessId != screen["pid"] or stopped():
            fail("The reviewed application changed. No input issued.")
        if auto.GetForegroundWindow() != screen["handle"]:
            previous.SetFocus()
            wait_for(lambda: auto.GetForegroundWindow() == screen["handle"], .5)
    win = bound(auto,screen,stopped)
    screen.pop("controls",None)
    if op == "open_result":
        return open_result(auto,win,screen,target,stopped)
    if op=="inspect":
        if clean(target) == "screen summary":
            from .vision import summarize_window
            request = state["objective"]
            if (not re.search(r"\b(?:summari[sz]e|read|describe|summary)\b",request,re.I)
                    or not re.search(r"\b(?:screen|window|display)\b",request,re.I)):
                fail("Reading window contents requires an explicit screen summary request.")
            summary = summarize_window(request,expected=screen,stopped=stopped)
            bound(auto,screen,stopped)
            return result(summary,screen)
        if clean(target) == "tab title":
            from .vision import BROWSERS
            if process_name(win.ProcessId) in BROWSERS:
                title = win.Name.strip()
                if title:
                    return result("Browser title: " + title[:180], screen)
        screen["controls"] = labels(auto, win)
        return result(f"Observed {len(screen['controls'])} controls in {screen['app']}",screen)
    if op=="type":
        return type_literal(auto,win,screen,target,stopped)
    if op=="key":
        keys = target.lower().replace(" ","").split("+")
        if (not 1<=len(keys)<=4 or not all(k in mouse.KEYBOARD_KEYS for k in keys)
                or any(k.startswith("win") or k in ("command","option") for k in keys)):
            if any(k.startswith("win") or k in ("command","option") for k in keys):
                fail("Unsupported keyboard shortcut.")
            raise ToolError("Unsupported shortcut. No input sent. Visible controls: "+str(labels(auto,win))[:1800], "observe")
        field = auto.GetFocusedControl()
        if field and field.IsPassword:
            fail("Sign in directly in the app, then continue. Never put your password in Shadow.")
        if not field:
            raise ToolError("No keyboard focus. No input sent. Visible controls: "+str(labels(auto,win))[:1800], "observe")
        bound(auto,screen,stopped)
        mouse.hotkey(*keys,interval=.012,_pause=False)
        time.sleep(.22)
        bound(auto,screen,stopped)
        return result(f"Pressed {target} in {screen['app']}; focus retained",screen)
    if op=="scroll":
        if not re.fullmatch(r"-?\d{1,2}",target) or not 1<=abs(int(target))<=20:
            fail("Scroll must be between 1 and 20 notches.")
        rect = win.BoundingRectangle
        move_to(rect.xcenter(),rect.ycenter())
        bound(auto,screen,stopped)
        mouse.scroll(int(target),_pause=False)
        return result(f"Issued {target} wheel notches in {screen['app']}",screen)
    if op not in ("check","click","invoke","double_click","right_click","move"):
        fail("Unsupported desktop operation.")
    node = wait_for(lambda: locate(auto,win,target,op=="check"),.45)
    if not node and op in ("move","click","double_click","right_click"):
        try:
            revealed = reveal_exact(auto,win,target,screen,stopped)
        except ToolError:
            raise
        except Exception:
            # Some accessibility providers advertise scrolling but reject it.
            revealed = False
        if revealed:
            node = wait_for(lambda: locate(auto,win,target),.6)
    if not node and op != "invoke" and (state.get("current") or {}).get("tool") == "input":
        bound(auto,screen,stopped)
        options = near_controls(auto,win,target,op)
        if options:
            raise TargetChoices("control", options)
    if not node and op == "check":
        fail("Could not verify " + target + ". Inspect the result before continuing.")
    if not node:
        bound(auto,screen,stopped)
        available = labels(auto,win)
        raise ToolError("Target missing or ambiguous: "+target+". Visible controls: "+str(available)[:1800], "observe")
    if op=="check":
        return result("Observed "+target,screen)
    if op == "invoke":
        pattern = node.GetInvokePattern() if node.ControlTypeName == "ButtonControl" else None
        if not pattern or not node.IsEnabled:
            raise ToolError("This button has no accessibility action.", "observe")
        bound(auto,screen,stopped)
        pattern.Invoke(waitTime=.08)
        return result(f"Invoked {target} in {screen['app']}",screen)
    box = node.BoundingRectangle
    x,y = box.xcenter(),box.ycenter()
    if not mouse.onScreen(x,y):
        raise ToolError("Target is outside the primary screen. No click issued.", "observe")
    bound(auto,screen,stopped)
    move_to(x,y)
    bound(auto,screen,stopped)
    hit = auto.ControlFromPoint(x,y)
    role = hit.ControlTypeName if hit else "unknown"
    for _ in range(7):
        if not hit or hit.GetRuntimeId()==node.GetRuntimeId():
            break
        hit = hit.GetParentControl()
    if not hit or hit.GetRuntimeId()!=node.GetRuntimeId():
        # Chromium can return a generic hosting pane instead of the button.
        # Recheck the owning HWND, unique live control and unchanged position.
        import ctypes
        from ctypes import wintypes
        user = ctypes.windll.user32
        owner = user.GetAncestor(user.WindowFromPoint(wintypes.POINT(x,y)),2)
        live = locate(auto,win,target) if (role=="PaneControl" and owner==screen["handle"]
                and win.ClassName=="Chrome_WidgetWin_1" and node.ControlTypeName=="ButtonControl") else None
        if (not live or live.GetRuntimeId()!=node.GetRuntimeId() or tuple(mouse.position())!=(x,y)
                or (live.BoundingRectangle.xcenter(),live.BoundingRectangle.ycenter())!=(x,y)):
            raise ToolError(f"Windows reported {role} over {target}. No click issued.", "observe")
        bound(auto,screen,stopped)
    if op!="move":
        mouse.click(clicks=2 if op=="double_click" else 1,button="right" if op=="right_click" else "left",
                    interval=.035 if op=="double_click" else 0,_pause=False)
    return result(f"{op} on {target} in {screen['app']}",screen,x=x,y=y)


def execute(state,args,stopped):
    import uiautomation as auto
    with auto.UIAutomationInitializerInThread():
        handle = state.get("screen", {}).get("handle")
        if (not handle or args["op"] in ("open","focus","taskbar","restore","url","web_search") or
                (state.get("current") or {}).get("tool") == "review_input"):
            return perform(auto,state,args,stopped)
        # Observe transient foreground loss even while a UIA walk or pointer
        # animation is in flight. Never resume an input after focus bounced.
        finished = threading.Event()
        lost_focus = threading.Event()

        def monitor():
            while not finished.wait(.04):
                if auto.GetForegroundWindow() != handle:
                    lost_focus.set()
                    return

        def interrupted():
            if lost_focus.is_set():
                raise ToolError("Focus changed during execution. Check the last input.", "ambiguous", True)
            return stopped()

        threading.Thread(target=monitor, daemon=True).start()
        try:
            outcome = perform(auto,state,args,interrupted)
            interrupted()
            return outcome
        finally:
            finished.set()
