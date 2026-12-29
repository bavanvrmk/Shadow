"""Smoke-check native presentation without dispatching any automation command."""
import os
import sys
import time
from tempfile import TemporaryDirectory
from concurrent.futures import Future
from threading import Event
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt5.QtWidgets import QApplication
from ui.spotlight import SpotlightUI
from ui.theme import THEMES
from ui.toast import ToastWidget
from core.event_bus import event_bus, EVENT_VOICE_RECALIBRATE
from unittest.mock import patch

qt = QApplication([])
palette = SpotlightUI()
try:
    # Exercise enrollment independently of the user's persisted mode.
    palette.listener.mode = "owner"
    palette._motion = False
    palette.show_spotlight()
    palette.update()
    assert palette.winfo_height() == 58
    assert .7 < palette.attributes("-alpha") < .85
    palette._show_execution_view("Test command")
    palette.is_processing = True
    palette.update()
    assert (palette.winfo_width(),palette.winfo_height()) == (60,42)
    # Flush geometry without dispatching a real pointer Leave during this assertion.
    palette._expand(True)
    palette.update_idletasks()
    assert palette.winfo_width() == 380
    palette.is_processing = False
    palette._restore_search_view()
    def request_setup():
        result = Future()
        event_bus.emit(EVENT_VOICE_RECALIBRATE, result)
        palette._drain_ui_events()
        return result.result(timeout=1)
    prompted = Event()
    def simulate_mic(stopped, ready, progress, heard, **kwargs):
        assert kwargs["recalibrate"]
        ready()
        progress("Voice setup · 1 of 3\nRead this aloud.\nA quiet evening at home.")
        prompted.set()
        stopped.wait(5)
    with patch("core.speech.listen", side_effect=simulate_mic):
        for cancel in (True, False):
            prompted.clear()
            assert not request_setup()
            assert prompted.wait(2)
            palette._drain_ui_events()
            palette.update()
            assert palette._setup_panel.isVisible()
            assert "Recalibrate voice" in palette._setup_panel.text
            assert request_setup()
            if cancel:
                palette._setup_panel.dismiss()
            else:
                palette._voice_event("voice_setup", (palette.listener.session, ""))
            assert palette._setup_panel is None and not palette.listener.active
        with palette.listener._lock:
            pass
        palette._drain_ui_events()
    # Exercise the real cancellation path against an isolated task database.
    from core.agent.service import Service
    with TemporaryDirectory() as root, patch("ui.task_popup.chime"):
        service = Service(root=root)
        state = service.store.create("Test question")
        state.update(status="needs_input", question="Which document should I read?")
        service.store.save(state)
        palette._agent_task_id = state["id"]
        service._notify(state)
        palette._drain_ui_events()
        stale_reply = palette.listener.reply_window
        assert stale_reply is not None
        with patch("core.agent.service.get_service", return_value=service) as lookup:
            palette._task_popup.cancel_button.invoke()
            palette._task_popup.cancel_button.invoke()
            assert palette.listener.reply_window is None
            palette._voice_event("speech",(palette.listener.session,(stale_reply, "first one")))
            deadline = time.monotonic() + 3
            while palette._task_popup and time.monotonic() < deadline:
                time.sleep(.01)
                palette._drain_ui_events()
            assert service.store.get(state["id"])["status"] == "cancelled"
            assert not palette._task_popup and not palette.is_processing
            lookup.assert_called_once()
    for key in THEMES:
        palette.apply_theme(key)
        palette.update_idletasks()
        assert palette.current_theme == THEMES[key]
        assert len(palette._row_widgets) > 0
        palette._on_key_down(None)
        assert palette.selected_index == 1
        palette._agent_task_id = 'ui-check'
        palette.is_processing = True
        palette._on_task_status({'task_id': 'unrelated', 'status': 'awaiting_approval'})
        assert palette._ui_events.empty()
        replies = []
        palette._respond_to_task = lambda *args: replies.append(args)
        def show(status, **kwargs):
            palette._on_task_status(dict(task_id="ui-check",status=status,**kwargs))
            palette._drain_ui_events()
            palette.update()
            return palette._task_popup
        with patch("ui.task_popup.motion_enabled",return_value=False), patch("ui.task_popup.chime") as sound:
            popup = show("awaiting_approval", pending=dict(key="exact", action=dict(tool="review_input",args=dict(op="click",target="Delete"))))
        sound.assert_called_once()
        assert popup.attributes("-alpha") < 1
        popup.buttons["Proceed"].invoke()
        assert replies.pop() == ("ui-check", "approve", {"key":"exact"})
        popup = show("needs_input", hint="Which file?", question="Which file?")
        assert popup.voice_reply and popup.note.cget("text") == "Which file?"
        assert not hasattr(popup, "answer") and not replies
        assert popup.card.cget("corner_radius") >= 20
        assert popup.cancel_button.winfo_ismapped()
        assert popup.cancel_button.winfo_x() >= popup.note.winfo_x()+popup.note.winfo_width()
        if sys.platform == "win32":
            assert str(popup.attributes("-transparentcolor")) == "#000001"
        popup.cancel_button.invoke()
        assert replies.pop() == ("ui-check", "cancel", {})
        palette._cancel_running_task()
        assert replies.pop() == ("ui-check", "cancel", {})
        palette.listener.ready = True
        palette._voice_event("speech",(palette.listener.session,"My notes"))
        palette.listener.ready = False
        assert replies.pop() == ("ui-check","resume",{"feedback":"My notes"})
        popup = show("needs_input",question="Enter your password")
        assert not hasattr(popup,"answer") and not hasattr(popup,"voice_reply")
        assert popup.card.cget("corner_radius") >= 20
        popup.buttons["Cancel"].invoke()
        assert replies.pop()[1] == "cancel"
        palette._on_success(dict(task_id="ui-check",summary="Opened Paint"))
        palette._drain_ui_events()
        assert not palette._task_popup
        palette._restore_search_view()
    from core.speaker import Playback
    with patch("core.speaker.say",side_effect=lambda *a,**kw: Playback()) as say:
        palette._handle_pipeline_success(dict(summary="Physics starts at nine.",spoken=True))
        palette.update()
        assert palette._answer_popup.isVisible()
        from core.config_manager import addressed
        say.assert_called_once_with(addressed("Physics starts at nine."))
        reply = palette.listener.reply_window
        palette.listener.ready = True
        session = palette.listener.session
        for status in ("Speech detected…","Checking voice…","Transcribing…",""):
            palette._voice_event("voice_status",(session,status))
            assert not palette._playback.paused.is_set()
        palette._voice_event("speech",(session,(reply,"The door is open.")))
        assert not palette._playback.paused.is_set()
        palette._voice_event("speech",(session,(reply, "pause")))
        assert palette._playback.paused.is_set()
        palette._heard("resume")
        assert not palette._playback.paused.is_set()
        palette._heard("Repeat that slower.")
        assert say.call_args.kwargs["rate"] < 1
        palette._heard("Faster!")
        assert say.call_args.kwargs["rate"] == 1
        palette._heard("stop")
        assert palette._answer_popup is None
        assert palette.listener.reply_window is None
        with patch.object(palette, "_run_voice") as run:
            palette._voice_event("speech",(session,(reply, "Open a browser")))
            run.assert_not_called()
        palette.listener.ready = False
    pooled = tuple(row['row'] for row in palette._row_pool)
    palette.search_var.set('hey!! I wanna intimate a helloo to pranav through whatsapp')
    palette._update_suggestions()
    assert palette._row_widgets[0]['item']['command'] == palette.search_var.get()
    assert tuple(row['row'] for row in palette._row_pool) == pooled
    palette.search_var.set('unique custom command for UI check')
    palette._update_suggestions()
    assert palette._row_widgets[0]['item']['id'] == 'custom_run'
    palette.search_var.set('')
    palette._set_category('VISION')
    assert all(row['item']['category'] == 'VISION' for row in palette._row_widgets)
    toast = ToastWidget('UI verification', 'No automation was executed.', duration=1)
    qt.processEvents()
    assert toast.accessibleName() == 'UI verification'
    toast.close()
    print('Native palette: voice recalibration, legacy theme compatibility, critical prompts, clarification, silent completion, keyboard selection, filtering, custom input, and toast construction passed.')
finally:
    palette.destroy()
