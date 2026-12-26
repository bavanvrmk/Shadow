"""Offline coverage for direct chat commands. Never interacts with real contacts."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch

from core.agent.service import Service
from core.command_planner import compile_customer_intent_workflow, plan_command, needs_model
from core.whatsapp_intent import parse_message
from core.whatsapp_desktop import ContactQuestion, closest_contacts, locate, submit_message

REQUEST = "hey!! I wanna intimate a helloo to pranav through whatsapp"


class DirectMessages(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.planner = Mock(return_value='{"steps":[{"op":"whatsapp_send","target":"pranav","text":"helloo"}]}')
        self.service = Service(Path(root.name), model=Mock(side_effect=AssertionError("Workspace model called")),
                               desktop_model=self.planner)
        self.service.engine.notify = lambda _: None
        for name in ("resolve_contact", "submit_message"):
            mock = patch("core.whatsapp_desktop." + name)
            setattr(self, name, mock.start())
            self.addCleanup(mock.stop)
        self.resolve_contact.return_value = "Pranav CCEB"
        self.submit_message.return_value = "delivered"

    def settled(self, task):
        thread = self.service._threads.get(task["id"])
        if thread:
            thread.join(3)
            self.assertFalse(thread.is_alive())
        self.service.model.assert_not_called()
        return self.service.store.get(task["id"])

    def test_preserves_requested_text(self):
        for command, recipient, body in [
            (REQUEST, "pranav", "helloo"),
            ("Hey! Can you send Hello!! to Ravi Kumar via WhatsApp?", "Ravi Kumar", "Hello!!"),
            ("open whatsapp and search for Alex Smith and send Hi!", "Alex Smith", "Hi!"),
            ("WhatsApp Alice: Meet at 5?", "Alice", "Meet at 5?"),
            ("text Sam saying I'll be late on WhatsApp", "Sam", "I'll be late"),
            ("Send 'HELLO 👋' to Priya on WhatsApp", "Priya", "HELLO 👋"),
            ("message Alex hello on whatsapp", "Alex", "hello"),
        ]:
            with self.subTest(command=command):
                intent = parse_message(command)
                self.assertEqual((intent.recipient, intent.body), (recipient, body))
                steps = plan_command(command)
                self.assertEqual([s["action"] for s in steps], ["whatsapp_message"])
                self.assertFalse(needs_model(command, steps))
                self.assertEqual(compile_customer_intent_workflow(command, self.fail), steps)
        self.assertEqual(plan_command("hey!! can you open notepad"), [{"action":"launch_app","target":"notepad"}])
        self.assertIsNone(parse_message("open WhatsApp"))
        self.assertIsNone(parse_message("open notepad"))

    def test_explicit_send_once_without_a_second_prompt(self):
        state = self.settled(self.service.create(REQUEST, {"structured":True}))
        self.assertEqual(state["status"], "completed")
        self.planner.assert_called_once()
        self.resolve_contact.assert_called_once_with("pranav")
        self.assertEqual(self.submit_message.call_args.args[:2],("Pranav CCEB","helloo"))
        self.assertIsNone(state["pending"])
        with self.assertRaises(ValueError):
            self.service.command(state["id"], "approve", {"key":"stale"})
        self.submit_message.assert_called_once()

    def test_preview_or_invented_body_cannot_send(self):
        self.settled(self.service.command_task("Preview helloo to pranav on WhatsApp"))
        state = self.settled(self.service.command_task("Send goodbye to pranav on WhatsApp"))
        self.assertEqual(state["status"],"needs_input")
        self.submit_message.assert_not_called()

    def test_ambiguous_stops_without_replanning(self):
        self.resolve_contact.side_effect = ValueError("Several chats match.")
        state = self.settled(self.service.create(REQUEST))
        self.assertEqual(state["status"], "needs_input")
        self.assertIn("Several chats match.", state["unresolved"])
        self.submit_message.assert_not_called()

    def test_spoken_recipient_correction_keeps_message_and_does_not_replan(self):
        options = closest_contacts("Pratu", ["Priya", "Prithiv CCEA", "Alex"])
        self.assertIn("Prithiv CCEA", options)
        self.planner.return_value = '{"steps":[{"op":"whatsapp_send","target":"Pratu","text":"hello"}]}'
        self.resolve_contact.side_effect = [ContactQuestion("No matching chat.", options), "Prithiv CCEA"]
        state = self.settled(self.service.command_task("Send hello to Pratu via WhatsApp"))
        self.assertEqual(state["contact_prompt"]["choices"], options)
        self.submit_message.assert_not_called()
        with self.assertRaises(ValueError):
            self.service.command(state["id"],"resume",{"feedback":"Pratu."})
        self.service.command(state["id"],"resume",{"feedback":"I meant Prithiv."})
        corrected = self.settled(state)
        self.assertEqual(corrected["status"],"completed")
        self.assertEqual(corrected["objective"],"Send hello to Prithiv via WhatsApp")
        self.planner.assert_called_once()
        self.assertEqual([c.args[0] for c in self.resolve_contact.call_args_list],["Pratu","Prithiv"])
        self.submit_message.assert_called_once()
        self.assertEqual(self.submit_message.call_args.args[:2], ("Prithiv CCEA","hello"))

    def test_no_guessed_contact_correction_and_cancel(self):
        self.planner.side_effect = ['{"question":"Who should receive hello?"}', self.planner.return_value]
        state = self.settled(self.service.create("Send hello via WhatsApp"))
        self.assertEqual(state["status"], "needs_input")
        self.resolve_contact.assert_not_called()
        self.service.command(state["id"], "resume", {"feedback": REQUEST})
        self.assertEqual(self.settled(state)["status"], "completed")
        self.submit_message.assert_called_once()

    def test_desktop_checks_existing_draft_and_invokes_only_verified_button(self):
        auto = MagicMock()
        row, field, button = Mock(), Mock(), Mock()
        field.Name = "Type a message to Alex"
        field.GetParentControl.return_value.ClassName = "html-footer"
        value = field.GetValuePattern.return_value
        value.Value = "Private draft"
        button.Name, button.ControlTypeName, button.IsEnabled = "Send", "ButtonControl", True
        auto.WalkControl.return_value = [(button, 2)]
        auto.SendUnicodeChar.side_effect = lambda char: setattr(value, "Value", value.Value + char)
        invoke = button.GetInvokePattern.return_value.Invoke
        invoke.side_effect = lambda **kwargs: setattr(value, "Value", "")
        with patch("core.whatsapp_desktop.message_rows",return_value=[]), \
             patch("core.whatsapp_desktop.check_receipt",return_value="delivered"), \
             patch.dict("sys.modules", uiautomation=auto), patch("core.whatsapp_desktop.existing_window"), \
             patch("core.whatsapp_desktop.select_chat"), patch("core.whatsapp_desktop.point_and_click"), \
             patch("core.whatsapp_desktop.composer", return_value=field), \
             patch("core.whatsapp_desktop.focused", return_value=True):
            with self.assertRaisesRegex(ValueError, "draft"):
                submit_message("Alex", "hello", lambda: False)
            invoke.assert_not_called()
            auto.SendUnicodeChar.assert_not_called()
            value.Value = ""
            submit_message("Alex", "hello", lambda: False)
            invoke.assert_called_once()
            auto.SendKey.assert_not_called()

    def test_receipt_needs_new_outgoing_exact_message_in_verified_chat(self):
        from core.whatsapp_desktop import check_receipt
        auto, row = Mock(), Mock()
        row.GetRuntimeId.return_value = (123,)
        row.IsOffscreen = False
        author = Mock(ControlTypeName="GroupControl", Name="You:")
        text = Mock(ControlTypeName="TextControl", Name="helloo")
        label = Mock(ControlTypeName="GroupControl", Name=" Delivered ")
        auto.WalkControl.return_value = [(author,4),(text,6),(label,6)]
        with patch("core.whatsapp_desktop.message_rows",return_value=[row]), \
             patch("core.whatsapp_desktop.composer",return_value=Mock()) as composer:
            def read(before=()):
                return check_receipt(auto,Mock(),"Pranav","helloo",before,seconds=0)
            self.assertEqual(read(),"delivered")
            self.assertIsNone(read({(123,)}))
            author.Name = "Someone else"
            self.assertIsNone(read())
            author.Name = "You:"
            text.Name = "hello"
            self.assertIsNone(read())
            text.Name = "helloo"
            composer.return_value = None
            self.assertIsNone(read())

    def test_ai_recovers_before_any_send_and_preserves_exact_draft(self):
        from core.whatsapp_desktop import ChatNotReady
        self.submit_message.side_effect = [ChatNotReady("Composer obscured"),"delivered"]
        self.planner.side_effect = [self.planner.return_value, '{"steps":[{"op":"recover","target":"refocus"}]}']
        with patch("core.whatsapp_desktop.recover_chat") as recover:
            task = self.settled(self.service.command_task(REQUEST))
        self.assertEqual(task["status"],"completed")
        self.assertEqual(task["evidence"][-1]["status"],"delivered")
        self.assertEqual(recover.call_args.args[0],"refocus")
        self.assertIn("Composer obscured",self.planner.call_args.args[0])
        self.assertNotIn("helloo",self.planner.call_args.args[0])
        self.assertEqual(self.submit_message.call_args.args[:2],("Pranav CCEB","helloo"))
        self.resolve_contact.assert_called_once()

    def test_uncertain_delivery_cannot_trigger_repeat_or_replanning(self):
        from core.agent.registry import ToolError
        self.submit_message.side_effect = ToolError("Not verified","ambiguous",True)
        task = self.settled(self.service.command_task(REQUEST))
        self.assertEqual(task["status"],"uncertain")
        self.submit_message.assert_called_once()
        self.planner.assert_called_once()

    def test_identical_requests_are_planned_afresh(self):
        self.settled(self.service.command_task(REQUEST))
        self.planner.return_value = '{"question":"Which contact?"}'
        second = self.settled(self.service.command_task(REQUEST))
        self.assertEqual(second["status"],"needs_input")
        self.assertEqual(self.planner.call_count,2)
        self.submit_message.assert_called_once()

    def test_search_is_separate_from_sending(self):
        self.planner.return_value = '{"steps":[{"op":"whatsapp_search","target":"Pranav"}]}'
        result = self.settled(self.service.command_task("Find Pranav on WhatsApp"))
        self.assertEqual(result["status"], "completed")
        self.assertIsNone(result["draft"])
        self.submit_message.assert_not_called()

    def test_attachment_requires_name_and_approval_for_resolved_chat(self):
        self.planner.return_value = '{"steps":[{"op":"whatsapp_file","target":"Pranav","text":"notes.pdf"}]}'
        missing = self.settled(self.service.command_task("Open that WhatsApp file"))
        self.assertEqual(missing["status"], "needs_input")
        self.resolve_contact.assert_not_called()
        with patch("core.whatsapp_desktop.open_attachment") as open_file:
            state = self.settled(self.service.command_task("Open notes.pdf from Pranav in WhatsApp"))
            self.assertEqual(state["status"],"completed")
            open_file.assert_called_once()
            self.assertEqual(open_file.call_args.args[:2], ("Pranav CCEB","notes.pdf"))
        self.submit_message.assert_not_called()

    def test_search_checks_clear_before_entering_new_name(self):
        from core.whatsapp_desktop import search
        auto, field = Mock(), Mock()
        value = field.GetValuePattern.return_value
        value.Value = "Old search"
        def press(key, **kwargs):
            if key == 8:
                value.Value = ""
        auto.SendKey.side_effect = press
        auto.SendUnicodeChar.side_effect = lambda c, **kw: setattr(value,"Value",value.Value+c)
        with patch("core.whatsapp_desktop.point_and_click"), patch("core.whatsapp_desktop.search_field",return_value=field), \
             patch("core.whatsapp_desktop.focused",return_value=True):
            search(auto, Mock(), Mock(), "Alex")
        self.assertEqual(value.Value, "Alex")
        auto.ReleaseKey.assert_called_once()

    def test_search_tolerates_uppercase_without_retyping(self):
        from core.whatsapp_desktop import search
        auto, field = Mock(), Mock()
        field.GetValuePattern.return_value.Value = "ALEX"
        with patch("core.whatsapp_desktop.point_and_click"), patch("core.whatsapp_desktop.search_field",return_value=field), \
             patch("core.whatsapp_desktop.focused",return_value=True):
            search(auto, Mock(), Mock(), "Alex")
        auto.SendUnicodeChar.assert_not_called()

    def test_failed_keyboard_clear_clicks_button_then_reacquires_new_field(self):
        from core.whatsapp_desktop import search
        auto, root, side, button = Mock(), Mock(), Mock(), Mock()
        old, new = Mock(), Mock()
        old.GetValuePattern.return_value.Value = "Old search"
        value = new.GetValuePattern.return_value
        value.Value = ""
        auto.SendUnicodeChar.side_effect = lambda c: setattr(value, "Value", value.Value+c)
        with patch("core.whatsapp_desktop.point_and_click") as point, \
             patch("core.whatsapp_desktop.search_field",side_effect=[old,new]), \
             patch("core.whatsapp_desktop.sidebar",return_value=side), \
             patch("core.whatsapp_desktop.clear_button",return_value=button), \
             patch("core.whatsapp_desktop.focused",return_value=True):
            search(auto,root,side,"Alex")
        self.assertEqual([call.args[2] for call in point.call_args_list], [old,button,new])
        self.assertEqual(value.Value,"Alex")

    def test_host_document_hit_is_accepted_only_in_whatsapp(self):
        from core.whatsapp_desktop import point_and_click
        auto, root, field, doc = Mock(), Mock(), Mock(), Mock()
        field.IsOffscreen = False
        auto.GetForegroundControl.return_value = root
        auto.ControlFromPoint.return_value = doc
        doc.ControlTypeName = "DocumentControl"
        doc.GetParentControl.return_value = root
        root.GetParentControl.return_value = None
        with patch("core.whatsapp_desktop.move_to") as move:
            point_and_click(auto,root,field)
            move.assert_called_once()
            doc.GetParentControl.return_value = None
            with self.assertRaises(ValueError):
                point_and_click(auto,root,field)
        field.Click.assert_called_once()

    def test_lookup_rejects_two_similar_names(self):
        with patch("core.whatsapp_desktop.search"), patch("core.whatsapp_desktop.sidebar"), \
             patch("core.whatsapp_desktop.search_field") as field, patch("core.whatsapp_desktop.chat_rows") as rows:
            field.return_value.GetValuePattern.return_value.Value = "Alex"
            rows.return_value = [("Alex Chen", Mock()), ("Alex E", Mock())]
            with self.assertRaisesRegex(ValueError, "Several chats"):
                locate(Mock(), Mock(), "Alex")

    def test_hidden_search_result_must_become_stably_visible(self):
        hidden, visible = Mock(IsOffscreen=True), Mock(IsOffscreen=False)
        with patch("core.whatsapp_desktop.search"), patch("core.whatsapp_desktop.sidebar"), \
             patch("core.whatsapp_desktop.search_field") as field, patch("core.whatsapp_desktop.chat_rows") as rows:
            field.return_value.GetValuePattern.return_value.Value = "Alex"
            rows.side_effect = [[("Alex Chen", row)] for row in (hidden,visible,visible)]
            self.assertEqual(locate(Mock(),Mock(),"Alex"),("Alex Chen",visible))
            self.assertEqual(rows.call_count,3)
