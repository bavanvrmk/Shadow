from unittest.mock import Mock, patch
from core.agent.conversation import context_for, requested_app
from core.agent.navigation import direct_steps, explorer_steps
from core.voice import voice_intent
from ui.voice import VoiceControls


def test_new_app_leaves_timetable():
    prior = {"source":{"op":"keyword","target":"my timetable"}}
    for request in ("Open File Explorer.", "Hello, open File Explorer.",
                    "Open File Explorer and then click on Downloads"):
        assert context_for(request, prior) is None
        assert direct_steps(request, None)[0] == {"op":"open","target":"file explorer"}
    assert context_for("What about tomorrow?", prior) == prior
    assert not requested_app("Open my file")
    assert not direct_steps("Open File Explorer and delete Downloads", None)


def test_ordered_navigation():
    steps = direct_steps("Open File Explorer, then go to Pictures and click on Downloads", None)
    assert [s["target"] for s in steps] == ["file explorer","Pictures","Downloads"]
    assert explorer_steps("Click on Downloads.")[0]["op"] == "focus"
    assert not explorer_steps("Click on Downloads and send a file")
    assert not direct_steps("Click on Downloads", None)
    assert direct_steps("Open Brave Browser.", None)[0]["target"] == "brave"


def test_mute_is_a_control_only():
    for text in ("Stop listening!", "Shadow, mute the mic", "Can you stop listening please?",
                 "turn off your microphone", "go on mute"):
        assert voice_intent(text, "busy")[0] == "mute"
    for text in ("stop", "type stop listening", "mute Spotify", "don't stop listening"):
        assert voice_intent(text)[0] != "mute"


def test_mute_during_task_chimes_once():
    ui = Mock()
    ui.listener.active = True
    with patch("core.voice.mute_chime") as sound:
        VoiceControls._heard(ui, "stop listening", implicit=True)
        ui.listener.active = False
        VoiceControls._heard(ui, "mute")
        ui._toggle_voice.assert_called_once()
        sound.assert_called_once()
        ui._run_voice.assert_not_called()


def test_custom_chime_has_two_soft_descending_notes():
    import numpy as np
    import threading
    from core.voice import mute_chime
    written = threading.Event()
    with patch("sounddevice.query_devices", return_value={"default_samplerate":48000}), \
            patch("sounddevice.OutputStream") as stream:
        write = stream.return_value.__enter__.return_value.write
        write.side_effect = lambda samples: written.set()
        mute_chime()
        assert written.wait(2)
        samples = write.call_args.args[0]
    assert len(samples) == 23040
    assert 0.1 < np.max(np.abs(samples)) < 0.4
    for start, expected in ((0, 880), (7680, 587)):
        segment = samples[start:start+4096] * np.hanning(4096)
        peak = np.argmax(np.abs(np.fft.rfft(segment, 48000)))
        assert abs(peak - expected) <= 1


def test_followup_refuses_replaced_explorer_window():
    import pytest
    from core.agent.windows_input import activate
    from core.agent.registry import ToolError
    auto = Mock()
    window = auto.ControlFromHandle.return_value
    window.NativeWindowHandle = 42
    window.ClassName = "OtherWindow"
    with pytest.raises(ToolError, match="original File Explorer"):
        activate(auto, "file explorer", False, lambda: False, explorer_handle=42)
    window.SetFocus.assert_not_called()
    auto.GetRootControl.assert_not_called()


def test_lost_explorer_reply_never_clicks_an_unrelated_window():
    ui = Mock()
    ui._folder_reply = ui.listener.reply_window = object()
    ui.is_processing = False
    ui._folder_handle = 100
    with patch("ui.voice.ctypes") as api:
        api.windll.user32.IsWindow.return_value = False
        VoiceControls._heard(ui, "Click on Send", implicit=True)
        ui._run_voice.assert_not_called()
        VoiceControls._heard(ui, "Click on Downloads.", implicit=True)
        ui._run_voice.assert_called_once_with("Open File Explorer and Click on Downloads.")
        assert ui.listener.reply_window is None
