"""No microphone, real recipients or live desktop inputs."""
from queue import Queue
import threading
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
from core.voice import contact_reply, voice_intent
from core.agent.service import Service
from ui.voice import VoiceControls


class SpeechTests(TestCase):
    def test_spoken_selection(self):
        choices = ["Alex Gray","Alex Chen"]
        self.assertEqual(contact_reply("The second one.",choices),"Alex Chen")
        self.assertEqual(contact_reply("Number one",choices),"Alex Gray")
        self.assertEqual(contact_reply("1.",choices),"Alex Gray")
        self.assertEqual(contact_reply("No, I meant Alex Chen.",choices),"Alex Chen")
        self.assertEqual(contact_reply("It's spelled P-R-I-T-H-I-V.",choices),"Prithiv")
        self.assertEqual(contact_reply("A. L. E. X.",choices),"Alex")
        self.assertEqual(contact_reply("Alex C C E A",choices),"Alex C C E A")
        self.assertEqual(contact_reply("three",choices),"")
        self.assertEqual(contact_reply("yes",choices),"")

    def test_live_steering(self):
        self.assertEqual(voice_intent("Open Spotify"),("run","Open Spotify"))
        self.assertEqual(voice_intent("Open Paint","Open Spotify"),("steer","Open Paint"))
        self.assertEqual(voice_intent("While you're at it, open Calendar","Open Spotify"),
                         ("steer","Open Spotify\nAlso: open Calendar"))

    def test_correct_active_message_without_changing_recipient(self):
        previous="say hi to Alex on WhatsApp"
        for phrase in ("instead of saying hi, say how are you","Instead of saying high say how are you",
                       "actually say how are you instead"):
            self.assertEqual(voice_intent(phrase,previous),("replace","say how are you to Alex on WhatsApp"))
        self.assertEqual(voice_intent("instead of saying hi, say bye")[0],"unmatched")
        self.assertEqual(voice_intent("instead of saying hi, say bye","say hi hi to Alex")[0],"unmatched")

    def test_control_commands_are_not_substrings(self):
        self.assertEqual(voice_intent("Write the word stop","busy")[0],"steer")
        self.assertEqual(voice_intent("stop listening","busy")[0],"mute")
        self.assertEqual(voice_intent("Shadow, stop!","busy")[0],"cancel")
        self.assertEqual(voice_intent("stop playing music","busy")[0],"steer")

    def test_wording_does_not_replace_a_recipient(self):
        self.assertEqual(voice_intent("instead of saying Alex say Bob","say hi to Alex")[0],"unmatched")
        self.assertEqual(voice_intent("instead of saying hi say ok","say hi to Hi on WhatsApp"),
                         ("replace","say ok to Hi on WhatsApp"))
        self.assertEqual(voice_intent("instead of saying hi say how are you","send a message to Alex saying hi"),
                         ("replace","send a message to Alex saying how are you"))

    def test_effects_prevent_replay(self):
        with TemporaryDirectory() as root:
            service=Service(root,desktop_model=Mock())
            state=service.store.create("say hi",{})
            for status,completed,failures in [
                ("completed",[],[]), ("uncertain",[],[]),
                ("paused",[dict(tool="send_chat",goal="1")],[]),
                ("paused",[],[dict(kind="ambiguous")])]:
                state.update(status=status,completed=completed,failures=failures)
                service.store.save(state)
                with self.assertRaises(ValueError):
                    service.steer(state["id"],"send another message")

    def test_voice_always_asks_planner_even_for_repeated_commands(self):
        with TemporaryDirectory() as root:
            model = Mock(return_value='{"question":"Which file?"}')
            service = Service(root, desktop_model=model)
            for _ in range(2):
                task = service.command_task("Open my notes", voice=True)
                service._threads[task["id"]].join(4)
                state = service.store.get(task["id"])
                self.assertTrue(state["guided"])
                self.assertEqual(state["status"], "needs_input")
            self.assertEqual(model.call_count, 2)

    def test_voice_delivery_waits_and_correction_replaces_pending_draft(self):
        with TemporaryDirectory() as root, patch("core.whatsapp_desktop.resolve_contact",return_value="Alex"), \
                patch("core.whatsapp_desktop.submit_message") as send:
            model=Mock(side_effect=['{"steps":[{"op":"whatsapp_send","target":"Alex","text":"hi"}]}',
                                    '{"steps":[{"op":"whatsapp_send","target":"Alex","text":"how are you"}]}'])
            service=Service(root,desktop_model=model)
            preview = threading.Event()
            service.engine.notify=lambda state: preview.set() if state.get("voice_preview") else None
            send.return_value = "delivered"
            original = "say hi to Alex on WhatsApp"
            task=service.command_task(original,voice=True)
            self.assertTrue(preview.wait(3))
            send.assert_not_called()
            action,updated=voice_intent("instead of saying hi, say how are you",original)
            self.assertEqual(action,"replace")
            service.interrupt(task["id"],"pause")
            service.steer(task["id"],updated)
            service._threads[task["id"]].join(6)
            result=service.store.get(task["id"])
            self.assertEqual(len(service.store.list()),1)
            self.assertEqual(result["objective"],updated)
            self.assertEqual(result["status"],"completed")
            send.assert_called_once()
            self.assertEqual(send.call_args.args[:2],("Alex","how are you"))


class SteeringTests(TestCase):
    def setUp(self):
        ui=self.ui=VoiceControls()
        ui._ui_events=Queue()
        ui._init_voice()
        ui.listener.active=ui.listener.ready=True
        ui._paint, ui._expand, ui.after = Mock(), Mock(), Mock()
        ui._run_voice=Mock()
        ui._task_popup=None
        ui.is_processing=True
        ui._agent_task_id=None
        ui._requested_command="Open Calculator"

    def test_live_mode_changes_drop_stale_speech_and_never_unmute_an_idle_mic(self):
        ui = self.ui
        ui.listener.mode = "owner"
        ui.is_visible = True
        old = ui.listener.session
        with patch("core.voice.threading.Thread") as worker:
            ui._voice_event("voice_input", "anyone")
            self.assertTrue(ui.listener.active)
            self.assertEqual(worker.call_args.kwargs["args"][-1], "anyone")
            ui._voice_event("speech", (old, "Open Paint"))
            self.assertIsNone(ui._voice_interrupt)
            ui._voice_event("voice_input", "owner")
            self.assertEqual(worker.call_args.kwargs["args"][-1], "owner")
            ui._voice_event("voice_input", "off")
            self.assertFalse(ui.listener.active)
            ui._toggle_voice()
            self.assertTrue(ui._recalibrate_voice())
            ui.listener.start()
            self.assertFalse(ui.listener.active)
            ui._voice_event("voice_input", "anyone")
            self.assertFalse(ui.listener.active)
            self.assertEqual(worker.call_count, 2)

    def test_noise_cannot_pause_cancel_or_replace_spoken_answer(self):
        from core.speaker import Playback
        ui = self.ui
        ui.is_processing = False
        ui._answer_popup = Mock()
        ui._answer_id = "active"
        ui._answer_text = "What time is class? You can say stop."
        ui._playback = Playback()
        ui._execute_command_text = Mock()
        ui._dismiss_answer = Mock()
        window = ui.listener.reply_window = object()
        for label in ("Speech detected…", "Checking voice…", "Transcribing…", ""):
            ui._voice_event("voice_status", (0,label))
            self.assertFalse(ui._playback.paused.is_set())
        for text in ("Um.", "And", "The door is open.", "Thanks!", "What time is class?", "Okay"):
            ui._voice_event("speech",(0,(window,text)))
        ui._voice_event("voice_status",(0,"Speech detected…"))
        ui._playback.finished.set()
        ui._voice_event("voice_status",(0,"Transcribing…"))
        ui._voice_event("speech",(0,(window,"Background talking.")))
        ui._voice_event("voice_status",(0,""))
        ui._execute_command_text.assert_not_called()
        ui._dismiss_answer.assert_not_called()
        ui._voice_event("speech",(0,(window,"What about tomorrow?")))
        ui._execute_command_text.assert_called_once_with("What about tomorrow?", voice=True, reply_to="active")
        ui._voice_event("speech",(0,(window,"Stop.")))
        ui._dismiss_answer.assert_called_once()

    def test_missed_speech_hint_is_silent_and_does_not_interrupt(self):
        from core.speech import HINTS
        ui = self.ui
        ui._voice_event("voice_hint",(0,HINTS["speaker"]))
        ui._expand.assert_not_called()
        self.assertFalse(ui._voice_note)
        ui.is_processing = False
        ui._voice_event("voice_hint",(0,HINTS["wake"]))
        self.assertEqual(ui._voice_label(), HINTS["wake"])
        ui._voice_event("voice_status",(0,"Speech detected…"))
        self.assertFalse(ui._voice_note)
        ui._run_voice.assert_not_called()

    def test_direct_app_request_during_answer_filters_echo_and_stale_replies(self):
        from core.speaker import Playback
        ui = self.ui
        ui.is_processing = False
        ui._answer_popup = Mock()
        ui._answer_id = "prior"
        ui._answer_text = "To try it, say open Calculator."
        ui._playback = Playback()
        ui._execute_command_text = Mock()
        window = ui.listener.reply_window = object()
        ui._voice_event("speech",(0,(object(),"Open WhatsApp.")))
        ui._voice_event("speech",(0,(window,"Open Calculator.")))
        ui._execute_command_text.assert_not_called()
        ui._voice_event("speech",(0,(window,"Open WhatsApp.")))
        ui._execute_command_text.assert_called_once_with("Open WhatsApp.",voice=True,reply_to="prior")

    def test_mic_check_does_not_steer_or_answer_a_pending_question(self):
        ui = self.ui
        ui._respond_to_task = Mock()
        with patch("core.speaker.say") as say, patch("core.config_manager.get_setting",return_value="Boss"):
            ui._heard("Am I audible?")
            self.assertIsNone(ui._voice_interrupt)
            ui.is_processing = False
            ui._task_popup = Mock(voice_reply=True, contact=None)
            ui._heard("Can you hear me?", implicit=True)
            self.assertEqual(say.call_count,2)
            say.assert_called_with("Yes, Boss. I can hear you.")
        ui._respond_to_task.assert_not_called()
        ui._run_voice.assert_not_called()

    def test_latest_direction_wins_before_binding(self):
        self.ui._voice_event("speech",(0,"while you are at it open Notepad"))
        self.assertEqual(self.ui._voice_interrupt,("steer","Open Calculator\nAlso: open Notepad"))
        self.ui._heard("open Paint")
        self.assertEqual(self.ui._voice_interrupt,("steer","open Paint"))
        self.ui._run_voice.assert_not_called()

    def test_steer_in_flight_and_stop(self):
        ui = self.ui
        ui._interrupt_running = True
        ui._heard("open Paint")
        ui._heard("open Notepad instead")
        self.assertEqual(ui._voice_interrupt, ("replace","open Notepad"))
        ui._heard("stop")
        self.assertEqual(ui._voice_interrupt, ("cancel",""))

    def test_spoken_contact_is_a_reply_not_another_task(self):
        ui = self.ui
        ui._task_popup = Mock(contact={"query":"Pratu","choices":["Prithiv CCEA"]})
        ui.is_processing = False
        ui._agent_task_id = "current"
        ui._respond_to_task = Mock()
        ui._heard("Prithiv.")
        ui._respond_to_task.assert_called_once_with("current","resume",{"feedback":"Prithiv."})
        self.assertIsNone(ui._voice_interrupt)

    def test_general_spoken_answer_resumes_same_task(self):
        ui = self.ui
        ui.is_processing = False
        ui._task_popup = Mock(voice_reply=True,contact=None)
        ui._agent_task_id = "waiting"
        ui._respond_to_task = Mock()
        ui._voice_event("speech",(0,"The second spreadsheet"))
        ui._respond_to_task.assert_called_once_with("waiting","resume",{"feedback":"The second spreadsheet"})
        self.assertIsNone(ui._voice_interrupt)
        ui._run_voice.assert_not_called()

    def test_cancel_during_question_never_submits_a_reply_or_needs_original_command(self):
        ui = self.ui
        ui.is_processing = False
        ui._requested_command = None
        ui._agent_task_id = "waiting"
        for contact in (None, {"query":"Sam","choices":["Sam A"]}):
            ui._task_popup = Mock(voice_reply=True, contact=contact)
            for text in ("stop", "Please cancel.", "never mind", "dismiss"):
                ui._respond_to_task = Mock()
                ui._heard(text, implicit=True)
                ui._respond_to_task.assert_called_once_with("waiting", "cancel", {})
                self.assertIsNone(ui._voice_interrupt)
        ui._run_voice.assert_not_called()

    def test_spoken_yes_does_not_approve_critical_action(self):
        ui = self.ui
        ui.is_processing = False
        ui._task_popup = Mock(voice_reply=False, contact=None)
        ui._respond_to_task = Mock()
        ui._heard("Yes.")
        ui._respond_to_task.assert_not_called()
        self.assertIsNone(ui._voice_interrupt)

    def test_new_direction_during_recipient_prompt(self):
        ui = self.ui
        ui.is_processing = False
        ui._task_popup = Mock(contact={"query":"Pratu","choices":["Prithiv CCEA"]})
        ui._respond_to_task = Mock()
        ui._heard("Open Calculator")
        ui._respond_to_task.assert_not_called()
        self.assertEqual(ui._voice_interrupt,("steer","Open Calculator"))

    def test_stop_before_task_id(self):
        self.ui._heard("please stop")
        self.assertEqual(self.ui._voice_interrupt,("cancel",""))
        self.assertFalse(self.ui._interrupt_running)

    def test_stale_and_empty_audio_ignored(self):
        self.ui._voice_event("speech",(0," "))
        self.ui.listener.stop()
        self.ui._voice_event("speech",(0,"Open Notepad"))
        self.assertIsNone(self.ui._voice_interrupt)
        self.ui._run_voice.assert_not_called()
