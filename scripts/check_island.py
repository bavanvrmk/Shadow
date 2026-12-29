"""Windows-only native shell integration check. Never sends input to other apps."""
import sys
import time
from pathlib import Path
from unittest.mock import patch

import win32gui
import win32process
import win32api
from PyQt5.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ui.native import NativeController
from core.event_bus import event_bus, EVENT_TASK_START


def pump(seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        controller.update()
        app.processEvents()
        time.sleep(.008)


def window():
    handles = []
    def collect(hwnd, _):
        if win32process.GetWindowThreadProcessId(hwnd)[1] == controller.shell.pid and win32gui.IsWindowVisible(hwnd):
            handles.append(hwnd)
    win32gui.EnumWindows(collect, None)
    return next((h for h in handles if win32gui.GetWindowText(h) == "Shadow Island"), None)


def size(hwnd):
    x,y,right,bottom = win32gui.GetWindowRect(hwnd)
    return right-x, bottom-y


app = QApplication([])
with patch.object(event_bus, 'emit') as events:
    controller = NativeController()
    try:
        for _ in range(100):
            pump(.1)
            if window():
                break
        hwnd = window()
        assert hwnd, "Rust window did not appear"
        pump(.6)
        idle = size(hwnd)
        controller.show_spotlight()
        pump(.8)
        expanded = size(hwnd)
        assert expanded[0] > idle[0]
        for key in b"HELLO\r":
            code = win32api.MapVirtualKey(key, 0) << 16
            win32gui.PostMessage(hwnd, 256, key, code | 1)
            pump(.05)
            win32gui.PostMessage(hwnd, 257, key, code | 0xC0000001)
            pump(.05)
        pump(.8)
        assert any(call.args[0] == EVENT_TASK_START and call.args[1]["command"].lower()=="hello"
                   for call in events.call_args_list), "Command did not reach the controller"
        assert controller.is_processing
        working = size(hwnd)
        controller._send(view="settings")
        pump(.8)
        assert size(hwnd)[1] > expanded[1]
        print("Rust island, command, working and settings sizes", idle,expanded,working,size(hwnd))
    finally:
        controller.shell.terminate()
        controller.shell.wait(timeout=5)
        controller.destroy()
