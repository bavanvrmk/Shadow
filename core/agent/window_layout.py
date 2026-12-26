"""Validate a model-selected window layout, place windows and verify visible bounds."""
from contextlib import contextmanager
import re
import time

from .registry import Result, ToolError

HALVES = ("left", "right", "top", "bottom")
GROUPS = ("columns", "rows", "grid")
_LAYOUT = re.compile(
    r"\b(side[ -](?:by|to)[ -]side|next to (?:each other|one another)|beside each other|"
    r"split(?: the| my)?[ -](?:screen|view|display)|split (?:them|between)|"
    r"stack(?:ed)?|tile(?:d)?|grid|columns|rows|horizontally|vertically|"
    r"above|below|on top of|beside|alongside|next to|"
    r"(?:on|to|at|in) (?:(?:the|my) )?(?:left|right|top|bottom)(?: half| side)?|"
    r"left and right|top and bottom|snap|one on each side|half (?:the )?screen|"
    r"each (?:taking |using )?half|(?:left|right|top|bottom) half)\b", re.I)
_COMMAND = re.compile(
    r"^(?:(?:hey|shadow|now|and|then|please|okay|ok|actually|just|go ahead and|"
    r"(?:can|could|would|will) you|i (?:want|need) you to)[ ,]+)*"
    r"(?:open|start|launch|bring up|show|put|place|arrange|position|move|set|i want|i need|"
    r"split|snap|tile|stack|display|organize|keep|have|line up)\b", re.I)


def requested(request):
    """Distinguish a layout command from a question or quoted message."""
    text = " ".join(request.replace("’","'").split())
    return bool(_COMMAND.match(text) and _LAYOUT.search(text) and not re.search(
        r"\b(?:send|message|reply|post|delete|remove|share|paste|type|write|click|"
        r"press|search|save|install|download|close|play|read|copy|forward|edit|"
        r"email to|don't|do not|compare|summari[sz]e|spreadsheet rows|cursor|mouse|"
        r"buttons?|images?|pictures?|photos?|icons?|tabs?|cells?|paragraphs?)\b", text, re.I))


def validate(request, layout, apps):
    if not requested(request) or layout not in GROUPS + HALVES:
        raise ToolError("Use a supported layout only for an explicit window arrangement.")
    valid_counts = (1,) if layout in HALVES else (2,3,4)
    if not isinstance(apps, list) or len(apps) not in valid_counts:
        raise ToolError("Choose one app for a half screen or two to four apps for a group.")
    if layout != "columns" and re.search(r"\b(side[ -](by|to)[ -]side|left and right|one on each side)\b",request,re.I):
        raise ToolError("For side by side use columns and include all requested apps.")
    if layout != "rows" and re.search(r"\b(top and bottom|on top of|above|below)\b",request,re.I):
        raise ToolError("For a vertical stack use rows in top-to-bottom order.")
    keys = set()
    for index, name in enumerate(apps):
        if (not isinstance(name, str) or name != name.strip()
                or not re.fullmatch(r"\w[\w .+&()-]{0,79}",name)):
            raise ToolError("Choose plain application names.")
        key = "".join(name.casefold().split())
        # Speech recognition can insert spaces inside names such as WhatsApp.
        literal = r"(?<!\w)" + r"\s*".join(map(re.escape,key)) + r"(?!\w)"
        if key in keys or not re.search(literal, request.casefold()):
            raise ToolError("Use distinct app names exactly as spoken by the user.")
        keys.add(key)
        placement = re.search(literal + r"\s+(?:on|to|at|in) (?:(?:the|my) )?(left|right|top|bottom)\b",
                              request.casefold())
        if placement and layout != "grid":
            edge = placement[1]
            expected = {"left":("columns",0), "right":("columns",len(apps)-1),
                        "top":("rows",0), "bottom":("rows",len(apps)-1)}
            if layout != edge and (layout,index) != expected[edge]:
                raise ToolError(f"Place {name} on the {edge}. Return all apps in visual order.")


def divisions(start, end, minimums):
    """Divide evenly, giving apps that enforce a minimum size the extra space."""
    remaining = end - start
    if sum(max(1,m) for m in minimums) > remaining:
        raise ToolError("The windows need more space than this display provides.", "unavailable")
    sizes = [0]*len(minimums)
    for count, i in enumerate(sorted(range(len(sizes)), key=minimums.__getitem__, reverse=True)):
        sizes[i] = max(minimums[i], remaining // (len(sizes)-count))
        remaining -= sizes[i]
    edges = [start]
    for size in sizes:
        edges.append(edges[-1]+size)
    return edges


def rectangles(work, layout, count, minimums=None):
    left, top, right, bottom = work
    if layout in HALVES:
        mid_x, mid_y = (left+right)//2, (top+bottom)//2
        return [dict(left=(left,top,mid_x,bottom), right=(mid_x,top,right,bottom),
                     top=(left,top,right,mid_y), bottom=(left,mid_y,right,bottom))[layout]]
    cols = count if layout == "columns" else 1 if layout == "rows" else 2
    rows = (count+cols-1)//cols
    widths, heights = [0]*cols, [0]*rows
    for i, (width,height) in enumerate(minimums or []):
        widths[i%cols] = max(widths[i%cols],width)
        heights[i//cols] = max(heights[i//cols],height)
    x, y = divisions(left,right,widths), divisions(top,bottom,heights)
    return [(x[i%cols], y[i//cols], x[i%cols+1], y[i//cols+1]) for i in range(count)]


@contextmanager
def physical_pixels():
    """DWM reports physical pixels, even on a scaled or secondary display."""
    import ctypes
    change = ctypes.WinDLL("user32").SetThreadDpiAwarenessContext
    change.argtypes = [ctypes.c_void_p]
    change.restype = ctypes.c_void_p
    previous = change(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    if not previous:
        raise ToolError("Cannot determine display scaling.", "unavailable")
    try:
        yield
    finally:
        change(previous)


def visible_bounds(handle):
    import ctypes
    from ctypes import wintypes
    import win32gui
    frame = wintypes.RECT()
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(handle), 9, ctypes.byref(frame), ctypes.sizeof(frame)):
        return win32gui.GetWindowRect(handle)
    return frame.left, frame.top, frame.right, frame.bottom


def move(handle, box):
    import win32con as c
    import win32gui as gui
    # Keep the invisible resize borders outside the requested visible rectangle.
    outer = gui.GetWindowRect(handle)
    visible = visible_bounds(handle)
    x,y,r,b = [dest+edge-frame for dest,edge,frame in zip(box,outer,visible)]
    gui.SetWindowPos(handle, c.HWND_TOP, x,y,r-x,b-y, c.SWP_NOACTIVATE | c.SWP_NOOWNERZORDER)


def within(actual, wanted):
    return all(abs(a-b) <= 3 for a,b in zip(actual,wanted))


def position(windows, layout, stopped):
    import win32api as api
    import win32gui as gui
    import win32process
    import win32con as c

    def valid(win):
        h = win["handle"]
        return (gui.IsWindow(h) and gui.IsWindowVisible(h)
                and win32process.GetWindowThreadProcessId(h)[1] == win["pid"])

    def check(win):
        if stopped() or not valid(win):
            raise ToolError("Window changed or layout stopped.", "unavailable")

    for win in windows:
        check(win)
    monitor = api.MonitorFromWindow(windows[0]["handle"], c.MONITOR_DEFAULTTONEAREST)
    work = api.GetMonitorInfo(monitor)["Work"]
    prior = [gui.GetWindowPlacement(w["handle"]) for w in windows]
    try:
        for win,placement in zip(windows,prior):
            check(win)
            if placement[1] in (c.SW_SHOWMINIMIZED, c.SW_SHOWMAXIMIZED):
                gui.ShowWindow(win["handle"], c.SW_RESTORE)
        time.sleep(.12)
        minimums = [(0,0)] * len(windows)
        for attempt in range(3):
            boxes = rectangles(work, layout, len(windows), minimums)
            for win,box in zip(windows,boxes):
                check(win)
                move(win["handle"],box)
            time.sleep(.12 + attempt*.08)
            measured = []
            for i, (win,box) in enumerate(zip(windows,boxes)):
                check(win)
                if gui.IsIconic(win["handle"]):
                    raise ToolError("An app was minimized during placement.", "unavailable")
                actual = visible_bounds(win["handle"])
                measured.append(actual)
                w,h = actual[2]-actual[0], actual[3]-actual[1]
                mw,mh = minimums[i]
                minimums[i] = (max(mw,w) if w>box[2]-box[0]+3 else mw,
                               max(mh,h) if h>box[3]-box[1]+3 else mh)
            if all(within(a,b) for a,b in zip(measured,boxes)):
                return measured
        raise ToolError("A window could not fit its requested area.", "unavailable")
    except Exception:
        # Never close a launched app, discard a document or move a replacement HWND.
        for win,placement in zip(windows,prior):
            if valid(win) and not stopped():
                try:
                    gui.SetWindowPlacement(win["handle"],placement)
                except gui.error:
                    pass
        raise


def arrange(request, layout, apps, stopped):
    import uiautomation as auto
    from .windows_input import activate
    validate(request,layout,apps)
    launch = not re.search(r"\b(?:already open|existing|without (?:opening|launching))\b",request,re.I)
    windows = []
    with auto.UIAutomationInitializerInThread():
        for name in apps:
            if stopped():
                raise ToolError("Stopped.", "unavailable")
            win = activate(auto,name,launch,stopped).data["screen"]
            if any(prev["handle"] == win["handle"] for prev in windows):
                raise ToolError("Two names resolved to the same window.", "unavailable")
            windows.append(win)
        with physical_pixels():
            boxes = position(windows,layout,stopped)
    description = {"columns":"side by side", "rows":"top to bottom", "grid":"in a grid"}.get(
        layout,"on the "+layout)
    return Result(f"Placed {', '.join(apps)} {description}.",
                  evidence=[dict(check="Verified visible window bounds",app=w["app"],
                                 handle=w["handle"],bounds=list(box)) for w,box in zip(windows,boxes)])
