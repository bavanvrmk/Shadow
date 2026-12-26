"""Exercise the model-to-input loop without issuing OS inputs or using an account."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from core.agent.registry import Result, ToolError
from core.agent.service import Service
from core.agent.windows_input import bound, locate, type_literal


def plan(*steps):
    return json.dumps({"steps":[{"op":op, "target":target} for op,target in steps]})


class DesktopLoop(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.model = Mock()
        self.service = Service(Path(tmp.name), desktop_model=self.model)
        self.service.engine.notify = lambda _:None
        target = patch("core.agent.windows_input.execute")
        self.input = target.start()
        self.addCleanup(target.stop)
        self.screen = {"handle":1, "pid":2, "app":"Example"}
        self.input.return_value = Result("Observed a window",data={"screen":self.screen},evidence=[{"window":1}])

    def run_task(self, command):
        task = self.service.command_task(command)
        return self.settle(task["id"])

    def settle(self, task_id):
        self.service._threads[task_id].join(4)
        self.assertFalse(self.service._threads[task_id].is_alive())
        return self.service.store.get(task_id)

    def test_model_decides_all_steps_and_window_switches(self):
        self.model.return_value = plan(("open","Writer"),("key","ctrl+n"),("type","A note"),
                                       ("focus","Studio"),("move","Brush"))
        task = self.run_task("Could you write something and point out the brush in my other app?")
        self.model.assert_called_once()
        self.assertEqual(task["status"],"completed")
        self.assertEqual([c.args[1]["op"] for c in self.input.call_args_list],
                         ["open","key","type","focus","move"])

    def test_unrecognized_sentence_does_not_become_a_click(self):
        self.model.return_value = '{"question":"Which file?"}'
        task = self.run_task("Take care of that one")
        self.input.assert_not_called()
        self.assertEqual(task["status"],"needs_input")
        self.assertEqual(task["unresolved"],["Which file?"])

    def test_invalid_plan_rejected_before_any_input(self):
        self.model.side_effect = [plan(("open","Example"),("shell","oops")), '{"question":"Clarify?"}']
        self.assertEqual(self.run_task("something unusual")["status"],"needs_input")
        self.input.assert_not_called()

    def test_inspection_is_fed_back_without_replaying_open(self):
        self.model.side_effect = [plan(("open","Example"),("inspect","controls")), plan(("click","Tools"))]
        self.screen["controls"]=["Button: Tools"]
        task = self.run_task("Select the toolbox")
        self.assertEqual(task["status"],"completed")
        self.assertIn("Button: Tools", self.model.call_args.args[0])
        self.assertEqual([call.args[1]["op"] for call in self.input.call_args_list],["open","inspect","click"])

    def test_missing_target_replans_without_replaying_prior_input(self):
        self.model.side_effect = [plan(("open","Example"),("click","Tools")),plan(("click","Toolbar"))]
        observed = self.input.return_value
        self.input.side_effect = [observed,ToolError("Visible controls: Toolbar", "observe"),observed]
        task = self.run_task("Tap the tool area")
        self.assertIn("Toolbar",self.model.call_args.args[0])
        self.assertEqual(task["status"],"completed")
        self.assertEqual(len(task["completed"]),2)

    def test_fix_only_failed_target_keeps_remaining_actions(self):
        self.model.side_effect = [plan(("open","Example"),("move","Toools"),("move","Next")),
                                  plan(("move","Tools"))]
        ok = self.input.return_value
        self.input.side_effect = [ok,ToolError("Visible controls: Tools","observe"),ok,ok]
        task = self.run_task("Point to Tools then Next")
        self.assertEqual(task["status"],"completed")
        self.assertIn("Correct just", self.model.call_args.args[0])
        self.assertEqual([call.args[1]["target"] for call in self.input.call_args_list],
                         ["Example","Toools","Tools","Next"])

    def test_missing_window_allows_same_app_only(self):
        self.model.side_effect = [plan(("focus","Example"),("move","Tools")),plan(("open","Example"))]
        ok = self.input.return_value
        self.input.side_effect = [ToolError("Window missing","observe"),ok,ok]
        self.assertEqual(self.run_task("Show Example tools")["status"],"completed")
        self.assertEqual([call.args[1]["op"] for call in self.input.call_args_list],["focus","open","move"])

    def test_backend_refocuses_after_launch_without_reopening(self):
        self.model.side_effect = [plan(("open","Example"),("move","Tools")),plan(("focus","Example"))]
        ok = self.input.return_value
        self.input.side_effect = [ToolError("Activation delayed","window_recovery"),ok,ok]
        task = self.run_task("Point to Tools in Example")
        self.assertEqual(task["status"],"completed")
        self.assertIn("Activation delayed", self.model.call_args.args[0])
        self.assertEqual([call.args[1]["op"] for call in self.input.call_args_list],["open","focus","move"])

    def test_failed_refocus_returns_to_model_for_another_method(self):
        self.model.side_effect = [plan(("open","Example"),("move","Tools")),
                                  plan(("focus","Example")),plan(("restore","Example"))]
        ok = self.input.return_value
        self.input.side_effect = [ToolError("Window delayed","window_recovery"),
                                  ToolError("Window not found","observe"),ok,ok]
        task = self.run_task("Point to Tools in Example")
        self.assertEqual(task["status"],"completed")
        self.assertIn("Window not found", self.model.call_args.args[0])
        self.assertEqual([c.args[1]["op"] for c in self.input.call_args_list],
                         ["open","focus","restore","move"])

    def test_click_can_switch_method_without_replaying_the_plan(self):
        self.model.side_effect = [plan(("open","Example"),("click","Play"),("check","Pause")),
                                  plan(("invoke","Play"))]
        ok = self.input.return_value
        self.input.side_effect = [ok,ToolError("No click issued","observe"),ok,ok]
        task = self.run_task("Play music in Example")
        self.assertEqual(task["status"],"completed")
        self.assertEqual([c.args[1]["op"] for c in self.input.call_args_list],
                         ["open","click","invoke","check"])

    def test_failed_shortcut_can_be_replaced_by_a_mouse_click(self):
        self.model.side_effect = [plan(("open","Example"),("key","space"),("check","Pause")),
                                  plan(("click","Player controls > Play"))]
        ok = self.input.return_value
        self.input.side_effect = [ok,ToolError("No keyboard focus. No input sent.","observe"),ok,ok]
        task = self.run_task("Play music in Example")
        self.assertEqual(task["status"], "completed")
        self.assertEqual([c.args[1]["op"] for c in self.input.call_args_list],
                         ["open","key","click","check"])

    def test_player_qualified_button_disambiguates_same_labels(self):
        player, card = Mock(), Mock()
        player.GetParentControl.return_value.Name = "Player controls"
        card.GetParentControl.return_value.Name = "Suggested album"
        with patch("core.agent.windows_input.controls",return_value=[(card,"Button","Play"),(player,"Button","Play")]):
            self.assertIsNone(locate(Mock(),Mock(),"Play"))
            self.assertIs(locate(Mock(),Mock(),"Player controls > Play"),player)

    def test_spotify_window_matches_process_even_when_title_is_track(self):
        from core.agent.windows_input import match_window
        auto = Mock()
        win = Mock(NativeWindowHandle=9, Name="Artist - Track", ProcessId=44, ControlTypeName="WindowControl")
        auto.GetRootControl.return_value.GetChildren.return_value = [win]
        with patch("core.agent.windows_input.process_name",return_value="spotify"):
            self.assertIs(match_window(auto,"Spotify"),win)

    def test_repair_cannot_turn_hover_into_click(self):
        self.model.side_effect = [plan(("open","Example"),("move","Tools")),plan(("click","Save"))]
        self.input.side_effect = [self.input.return_value,ToolError("Missing","observe")]
        self.assertEqual(self.run_task("Hover over Tools")["status"],"needs_input")
        self.assertEqual(self.input.call_count,2)

    def test_review_before_external_effect(self):
        self.model.return_value = plan(("focus","Example"),("click","Delete"))
        task = self.run_task("Delete the current file")
        self.assertEqual(task["status"],"awaiting_approval")
        self.input.assert_called_once()
        self.service.command(task["id"],"cancel")
        self.input.assert_called_once()

    def test_routine_return_does_not_interrupt(self):
        self.model.return_value = plan(("open","Example"),("key","Ctrl + Enter"))
        self.assertEqual(self.run_task("Submit form")["status"],"completed")
        self.assertEqual(self.input.call_count,2)

    def test_result_check_avoids_unrelated_suffixes(self):
        node = Mock()
        with patch("core.agent.windows_input.controls", return_value=[(node,"Text","History 48")]):
            self.assertIsNone(locate(Mock(),Mock(),"48",check=True))
        with patch("core.agent.windows_input.controls", return_value=[(node,"Text","Display is 48")]):
            self.assertIs(locate(Mock(),Mock(),"48",check=True),node)

    def test_repeat_invokes_ai_even_for_identical_navigation(self):
        self.model.return_value = plan(("open","Example"),("move","File"))
        self.run_task("Point to File")
        self.run_task("Point to File")
        self.assertEqual(self.model.call_count,2)
        self.assertEqual(self.input.call_count,4)

    def test_repeated_invalid_plan_stops_early(self):
        self.model.return_value = plan(("open","Example"),("invalid","File"))
        self.assertEqual(self.run_task("Find it")["status"],"needs_input")
        self.assertEqual(self.model.call_count,2)
        self.input.assert_not_called()

    def test_edge_matches_invisible_separator_and_ignores_minimized_duplicates(self):
        from core.agent.windows_input import match_window
        auto = Mock()
        def browser(handle, minimized):
            win = Mock(NativeWindowHandle=handle, Name="New tab - Personal - Microsoft\u200b Edge",
                       ProcessId=42, ControlTypeName="WindowControl", ClassName="Chrome_WidgetWin_1",
                       IsOffscreen=False)
            win.IsMinimize.return_value = minimized
            return win
        visible, hidden = browser(5,False), browser(9,True)
        auto.GetRootControl.return_value.GetChildren.return_value = [hidden,visible]
        with patch("core.agent.windows_input.process_name",return_value=""):
            self.assertIs(match_window(auto,"Microsoft Edge"),visible)
        with patch("core.agent.windows_input.process_name",return_value="msedge"):
            visible.Name = "A localized browser title"
            self.assertIs(match_window(auto,"Microsoft Edge"),visible)
        with patch("core.agent.windows_input.process_name",return_value="unrelated"):
            self.assertIsNone(match_window(auto,"Microsoft Edge"))

    def test_foreground_guard_and_ambiguity(self):
        auto = Mock()
        auto.GetForegroundWindow.return_value = 2
        with self.assertRaises(ToolError):
            bound(auto,self.screen,lambda:False)
        a,b=Mock(),Mock()
        with patch("core.agent.windows_input.controls",return_value=[(a,"RadioButton","Tools"),(b,"Text","Tools")]):
            self.assertIs(locate(auto,Mock(),"RadioButton: Tools"),a)
            self.assertIs(locate(auto,Mock(),"Tools"),a)
        with patch("core.agent.windows_input.controls",return_value=[(a,"Button","Same"),(b,"Button","Same")]):
            self.assertIsNone(locate(auto,Mock(),"Same"))



class EditorTyping(TestCase):
    def setUp(self):
        self.auto = Mock()
        self.screen = {"app":"Notepad", "pid":42, "handle":7}
        self.auto.GetForegroundWindow.return_value = 7
        self.win = self.auto.ControlFromHandle.return_value
        self.win.ProcessId = 42
        self.field = self.auto.GetFocusedControl.return_value
        self.field.configure_mock(IsPassword=False, ProcessId=42, HasKeyboardFocus=True,
                                  ClassName="RichEditD2DPT", ControlTypeName="DocumentControl")
        self.value = self.field.GetPattern.return_value
        self.value.configure_mock(Value="", IsReadOnly=False)
        outside = patch("core.whatsapp_desktop.belongs_to", return_value=False)
        outside.start()
        self.addCleanup(outside.stop)

    def write(self, text):
        return type_literal(self.auto, self.win, self.screen, text, lambda: False)

    def test_essay_inserted_once_with_verified_paragraphs(self):
        def insert(text, **kwargs):
            self.value.Value = text.replace("\r\n", "\r")
        self.value.SetValue.side_effect = insert
        result = self.write("தமிழ்\r\n\r\nFirst paragraph.\nSecond paragraph.")
        self.assertTrue(result.verified)
        self.value.SetValue.assert_called_once_with("தமிழ்\r\n\r\nFirst paragraph.\r\nSecond paragraph.", waitTime=.025)
        self.auto.SendUnicodeChar.assert_not_called()

    def test_multiline_in_unlisted_application(self):
        self.screen["app"] = "Other Editor"
        self.field.configure_mock(ClassName="TextBox", ControlTypeName="EditControl")
        self.value.SetValue.side_effect = lambda text, **kw: setattr(self.value,"Value",text)
        self.assertTrue(self.write("Title\n\nParagraph").evidence[0]["exact_insert"])

    def test_reject_unsafe_insertion(self):
        for obj, attr, change in (
            (self.field, "IsPassword", True), (self.field, "HasKeyboardFocus", False),
            (self.field, "ProcessId", 37), (self.field, "ClassName", "html-input-text"),
            (self.value, "Value", "existing text"), (self.value, "IsReadOnly", True),

        ):
            with self.subTest(attr=attr), patch.object(obj, attr, change), self.assertRaises(ToolError):
                self.write("one\n\ntwo")
        with self.assertRaises(ToolError):
            self.write("a\n\x00b")
        self.value.SetValue.assert_not_called()
        self.auto.SendUnicodeChar.assert_not_called()

    def test_partial_write_is_not_retried(self):
        self.value.SetValue.side_effect = lambda *a, **kw: setattr(self.value, "Value", "one\ntwo")
        with patch("core.agent.windows_input.wait_for", side_effect=lambda probe, _: probe()):
            with self.assertRaises(ToolError) as error:
                self.write("one\n\ntwo")
        self.assertTrue(error.exception.ambiguous)
        self.value.SetValue.assert_called_once()
