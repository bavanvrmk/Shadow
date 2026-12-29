"""Pipe between the native Windows island and the existing task/voice controller."""
import ctypes
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time
import webbrowser

from core import cohere_stt, speech
from core.voice import SPEECH_ACTIVITY
from core.config_manager import get_setting, save_settings, VOICE_INPUT_MODES
from ui.spotlight import SpotlightUI

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "native" / "target" / "debug" / "shadow.exe"
PREFERENCES = ("preferred_name","voice_input","voice_device","answer_voice","pii_redaction_enabled","visual_thinking_enabled")


class NativeController(SpotlightUI):
    def __init__(self):
        super().__init__()
        self.inbox = queue.SimpleQueue()
        self.shell = subprocess.Popen([str(EXE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW)
        self.last = None
        self.preview = None
        self.command = self.plan = self.tool = self.reply = ""
        self.answer_until = 0
        self.engine_available = bool(cohere_stt.runtime())
        self.next_state = 0
        self.native_pid = self.shell.pid
        threading.Thread(target=self._receive, daemon=True).start()
        self._origin = ctypes.windll.user32.GetForegroundWindow()
        self._refresh()
        self._sync()

    def _receive(self):
        for line in self.shell.stdout:
            try:
                self.inbox.put(json.loads(line))
            except ValueError:
                continue

    def _send(self, **data):
        if self.shell.poll() is None:
            try:
                self.shell.stdin.write(json.dumps(data)+"\n")
                self.shell.stdin.flush()
            except OSError:
                pass

    def _refresh(self):
        def read():
            from core.agent.service import get_service
            from core.llm_client import model_name
            rows = get_service().store.list()[:15]
            history = [dict(title=str(r.get("objective",""))[:150], status=r["status"],
                            detail=str((r.get("observations") or [{}])[-1].get("summary",""))[:800])
                       for r in rows]
            try:
                devices = list(speech.microphones())
            except Exception:
                devices = []
            self.inbox.put({"op":"data","history":history,"planner":model_name(),"devices":devices})
        threading.Thread(target=read,daemon=True).start()

    def _sync(self):
        if self.shell.poll() is not None:
            from PyQt5.QtWidgets import QApplication
            QApplication.quit()
            return
        try:
            while not self.inbox.empty():
                self._dispatch(self.inbox.get())
            now = time.monotonic()
            if now >= self.next_state:
                self.next_state = now + (.025 if self.listener.active or self.is_processing or getattr(self,"_answer_popup",None) else .05)
                hwnd = ctypes.windll.user32.GetForegroundWindow()
                pid = ctypes.c_ulong()
                ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if hwnd and pid.value not in (self.native_pid, os.getpid()) and not self.is_processing:
                    self._origin = hwnd
                answer = bool(getattr(self, "_answer_popup", None))
                talking = answer and not self._playback.finished.is_set() and not self._playback.paused.is_set()
                caption, word = self._playback.caption if talking else ("", 0)
                state = dict(active=self.listener.active, ready=self.listener.ready,
                             caption=caption, word=word,
                             talking=talking, answer=answer, waiting=bool(self._task_popup),
                             command=self.command, plan=self.plan, tool=self.tool, reply=self.reply,
                             hearing=self.listener.status in (*SPEECH_ACTIVITY, "Go ahead…"),
                             preview=bool(self.preview and self.preview == self._agent_task_id and self.is_processing),
                             level=round(speech.input_level,2) if self.listener.ready else 0,
                             mode=self.listener.mode, busy=bool(self.is_processing or self._task_popup or self._paused),
                             step=(self._step if self.is_processing or self._notice or self._task_popup
                                   else self.reply if now < self.answer_until else ""),
                             voice=self._voice_label(), hint=bool(self._voice_note),
                             engine=cohere_stt.status if self.engine_available else "Parakeet",
                             motion=self._motion)
                if state != self.last:
                    self._send(state=state)
                    self.last = state
        except Exception as exc:
            self._send(note=str(exc)[:110])
        finally:
            self.after(16,self._sync)

    def _dispatch(self, data):
        op = data["op"]
        if op == "run":
            command = data["text"].strip()
            self._execute_command_text(command,reply_to=self._follow_up(command))
        elif op == "mic":
            self._toggle_voice()
        elif op == "cancel":
            if getattr(self, "_answer_popup", None):
                self._dismiss_answer()
                self._show_notice("Cancelled by user.", 1450)
            else:
                self._cancel_running_task()
        elif op == "read":
            if getattr(self, "_answer_popup", None):
                self._answer_popup.show()
        elif op == "refresh":
            self._refresh()
        elif op == "data":
            self._send(history=data["history"], planner=data["planner"], devices=data["devices"],
                       preferences={k:get_setting(k) for k in PREFERENCES})
        elif op == "recalibrate":
            if "preferred_name" in data:
                save_settings({"preferred_name":data["preferred_name"]})
            self._send(note=self._recalibrate_voice() or "Read the three prompts aloud")
        elif op == "settings":
            webbrowser.open(os.environ["AGENT_WORKSPACE_URL"]+"/settings#voice")
        elif op == "save":
            p = data["preferences"]
            if (p.get("voice_input") not in VOICE_INPUT_MODES or p.get("answer_voice") not in ("windows","supertonic","off")
                    or not all(isinstance(p.get(k),bool) for k in ("pii_redaction_enabled","visual_thinking_enabled"))):
                raise ValueError("Check your preferences")
            changed = p["voice_device"] != get_setting("voice_device")
            if changed and p["voice_device"] and p["voice_device"] not in speech.microphones():
                raise ValueError("Microphone unavailable. Choose System default.")
            save_settings({k:p[k] for k in PREFERENCES})
            self._set_voice_input(p["voice_input"],device_changed=changed)
            self._send(note="Preferences saved")

    def show_spotlight(self):
        self._send(toggle=True)

    def _show_execution_view(self, command):
        self.command = command
        self.plan = self.tool = self.reply = ""
        self.answer_until = 0
        super()._show_execution_view(command)

    def _show_notice(self, text, duration):
        self.reply = "Cancelled by user." if text == "Stopped" else text
        super()._show_notice(self.reply, duration)

    def _present_answer(self, text, task_id=None):
        super()._present_answer(text, task_id)
        self.reply = self._answer_text
        self._send(view="answer")
        self.answer_until = time.monotonic() + 3
        if not self._playback.finished.is_set():
            self._answer_popup.hide()

    def _on_progress(self, data):
        super()._on_progress(data)
        if data and data.get("task_id") == self._agent_task_id:
            self.preview = data["task_id"] if data.get("preview") else None
            self.plan = data.get("plan") or self.plan
            self.tool = data.get("tool") or self.tool

    def toggle_spotlight(self):
        self.show_spotlight()

    def _toggle_voice(self):
        # Keep microphone toggles from expanding or focusing the island.
        self.is_visible = True
        try:
            super()._toggle_voice()
        finally:
            self.is_visible = False

    def _run_voice(self, command):
        self._voice_note = ""
        self._execute_command_text(command,voice=True)

    def _morph(self, *args, **kwargs):
        pass

    def _paint(self):
        pass

    def _tick_timer(self):
        # The Rust render loop animates the task state sent by _sync.
        pass
