import json
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch

from core.agent.desktop_plan import decode
from core.agent.registry import Result, ToolError
from core.agent.service import Service
from core.whatsapp_desktop import active_editor


class VisualLoop(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.model = Mock(return_value='{"steps":[{"op":"open","target":"Calculator"}]}')
        self.check = Mock()
        self.s = Service(root.name, desktop_model=self.model, visual_verifier=self.check)
        self.s.start = Mock()
        self.s.engine.notify = Mock()
        self.input = Mock(return_value=Result("Focused", data={"screen":{"app":"Calculator","handle":1}},
                                              evidence=[{"check":"foreground"}]))
        self.s.registry.get("input").handler = self.input
        self.task = self.s.command_task("Show Calculator")
        self.task_id = self.task["id"]

    def test_wait_is_read_only(self):
        self.check.side_effect = [dict(status="wait", evidence="loading"),
                                  dict(status="satisfied",evidence="keypad visible")]
        state = self.s.engine.run(self.task_id)
        self.assertEqual(state["status"],"completed")
        self.assertEqual(len(state["reviews"]),2)
        self.input.assert_called_once()

    def test_whatsapp_focus_verified_without_capture_only_for_the_bound_process(self):
        from core.agent.vision import VideoReviewer
        auto = MagicMock()
        auto.GetForegroundWindow.return_value = 44
        win = auto.ControlFromHandle.return_value
        win.ProcessId = 22
        win.IsMinimize.return_value = False
        state = dict(self.task, objective="Could you open my WhatsApp?",
                     screen=dict(handle=44, pid=22, app="WhatsApp"),
                     completed=[dict(goal="a",evidence=[{"handle":44}])],
                     observations=[dict(summary="Focused WhatsApp")],
                     plan=[dict(goal="a",tool="input",args=dict(op="open",target="WhatsApp"))])
        reviewer = VideoReviewer(self.s.store)
        with (patch.dict("sys.modules",uiautomation=auto),
              patch("core.agent.vision.process_name",return_value="whatsapp.root") as process,
              patch.object(reviewer, "follow", side_effect=ToolError("No capture")) as follow):
            self.assertEqual(reviewer(state)["status"],"satisfied")
            process.return_value = "chrome"
            with self.assertRaises(ToolError):
                reviewer(state)
            process.return_value = "whatsapp"
            auto.GetForegroundWindow.return_value = 45
            with self.assertRaises(ToolError):
                reviewer(state)
            follow.assert_not_called()
            with self.assertRaises(ToolError):
                reviewer(dict(state, objective="Open WhatsApp and read messages"))
            follow.assert_called_once()

    def test_mismatch_revises_and_checks_again(self):
        self.model.side_effect = [self.model.return_value, '{"steps":[{"op":"check","target":"One"}]}']
        self.check.side_effect = [dict(status="revise",evidence="keypad not visible"),
                                  dict(status="satisfied",evidence="keypad visible")]
        state = self.s.engine.run(self.task_id)
        self.assertIn("keypad not visible",self.model.call_args.args[0])
        self.assertEqual(state["status"],"completed")
        self.assertEqual([c.args[1]["op"] for c in self.input.call_args_list],["open","check"])

    def test_failed_frame_resume_never_repeats_input(self):
        self.check.side_effect = ValueError("bad response")
        self.assertEqual(self.s.engine.run(self.task_id)["status"],"needs_input")
        self.check.side_effect = None
        self.check.return_value = dict(status="satisfied", evidence="keypad")
        self.s.command(self.task_id,"resume")
        self.assertEqual(self.s.engine.run(self.task_id)["status"],"completed")
        self.input.assert_called_once()

    def test_read_only_check_shares_the_transition_frame(self):
        self.model.return_value = '{"steps":[{"op":"open","target":"Calculator"},{"op":"check","target":"One"}]}'
        self.check.return_value = dict(status="satisfied",evidence="Calculator")
        self.assertEqual(self.s.engine.run(self.task_id)["status"],"completed")
        self.check.assert_called_once()
        self.assertEqual(self.input.call_count,2)

    def test_early_success_does_not_skip_inputs(self):
        self.model.return_value = '{"steps":[{"op":"open","target":"Calculator"},{"op":"move","target":"One"}]}'
        self.check.return_value = dict(status="satisfied",evidence="Calculator")
        self.assertEqual(self.s.engine.run(self.task_id)["status"],"completed")
        self.assertEqual(self.check.call_count,2)
        self.assertEqual(self.input.call_count,2)

    def test_chat_name_from_editor_not_search(self):
        field = Mock(ControlTypeName="EditControl",Name="Type a message to Test User", IsOffscreen=False)
        auto = Mock()
        auto.WalkControl.return_value = [(Mock(ControlTypeName="EditControl",Name="Search",IsOffscreen=False),1),(field,1)]
        with patch("core.whatsapp_desktop.chat_panel",return_value=Mock()):
            self.assertEqual(active_editor(auto,Mock()),("Test User",field))

    def test_deictic_recipient_must_be_bound(self):
        state = dict(self.task,objective="Send hello to this chat", origin={"active_chat":"Test User"})
        plan = json.dumps({"steps":[dict(op="whatsapp_send",target="Test User",text="hello")]})
        self.assertTrue(decode(plan,state)["message"]["send"])
        with self.assertRaises(ToolError):
            decode(plan,dict(state,origin={}))

    def test_search_limited_to_literal_terms(self):
        raw = '{"steps":[{"op":"web_search","target":"intranet"}]}'
        for objective in ("Open intranet website","Search for intranet"):
            self.assertEqual(decode(raw,dict(self.task,objective=objective))["actions"][0]["args"]["target"],"intranet")
        with self.assertRaises(ToolError):
            decode(raw,self.task)

    def test_declines_visual_success_without_live_video(self):
        from core.agent.vision import VideoReviewer
        verifier = VideoReviewer(self.s.store)
        with patch.object(verifier, "follow") as follow, patch("core.agent.vision.review") as review:
            follow.return_value.observe.side_effect = ToolError("Window closed","observe")
            with self.assertRaises(ToolError):
                verifier(self.task)
            review.assert_not_called()

    def test_capture_rebind_and_close(self):
        from core.agent.vision import VideoReviewer
        verifier = VideoReviewer(self.s.store)
        with patch("core.agent.video.WindowVideo") as video, patch("core.agent.vision.target") as target:
            target.return_value = (10,None,{})
            video.side_effect = [Mock(closed=False, handle=h, region=None) for h in (10,20)]
            first = verifier.follow(self.task)
            self.assertIs(first,verifier.follow(self.task))
            target.return_value = (20,None,{})
            second = verifier.follow(self.task)
            first.close.assert_called_once()
            verifier.close()
            second.close.assert_called_once()

    def test_video_motion_and_buffer_disposal(self):
        import numpy as np
        from core.agent.video import WindowVideo
        stream = WindowVideo(42)
        pixels = np.zeros((16,16),dtype=np.uint8)
        stream.update(pixels)
        pixels = pixels.copy()
        pixels[:8,:] = 255
        stream.update(pixels)
        result = stream.observe(lambda:False)
        self.assertEqual((result["frames"],result["peak_change"]), (2,.5))
        self.assertTrue(result["stable"])
        stream.close()
        self.assertIsNone(stream.previous)
        with self.assertRaises(ToolError):
            stream.observe(lambda:False)

    def test_video_changes_during_review_require_another_observation(self):
        from core.agent.vision import VideoReviewer
        verifier = VideoReviewer(self.s.store)
        stream = Mock(closed=False,handle=12,region=None,last_motion=1.)
        stream.observe.return_value = dict(stable=True,frames=4)
        def changed(*args, **kwargs):
            stream.last_motion = 2.
            return dict(status="satisfied",evidence="Old window")
        with patch.object(verifier,"follow",return_value=stream), \
                patch("core.agent.vision.target",return_value=(12,None,{})), \
                patch("core.agent.vision.review",side_effect=changed):
            self.assertEqual(verifier(self.task)["status"],"wait")

    def test_local_shortcut_requires_complete_literal_request_and_evidence(self):
        from core.agent.vision import direct_evidence
        state = dict(self.task,objective="Open Calculator", screen={"app":"Calculator","handle":1,"pid":2},
                     completed=[dict(goal="a",evidence=[{"handle":1}])],
                     observations=[dict(summary="Focused Calculator")],
                     plan=[dict(goal="a",tool="input",args=dict(op="open",target="Calculator"))])
        self.assertEqual(direct_evidence(state),"Focused Calculator")
        self.assertIsNone(direct_evidence(dict(state,objective="Open Calculator and add 2 and 3")))
        self.assertIsNone(direct_evidence(dict(state,completed=[])))

    def test_ambient_contact_does_not_authorize_send(self):
        state = dict(self.task,objective="Identify this chat",origin={"active_chat":"Test User"})
        with self.assertRaises(ToolError):
            decode(json.dumps({"steps":[dict(op="whatsapp_send",target="Test User",text="Identify")]}),state)

    def test_changed_chat_prevents_search_fallback(self):
        from core import whatsapp_desktop as wa
        state = dict(self.task,origin={"active_chat":"Test User","chat_handle":42})
        with patch.object(wa,"ensure_chat",side_effect=ValueError("The active chat changed.")) as ensure, \
                patch.object(wa,"resolve_contact") as search:
            with self.assertRaises(ToolError):
                self.s._lookup(state,"Test User",{})
            self.assertTrue(ensure.call_args.kwargs["active_only"])
            search.assert_not_called()

    def test_repair_receives_failed_target_frame(self):
        self.model.side_effect = ['{"steps":[{"op":"open","target":"Calculator"},{"op":"move","target":"1"}]}',
                                  '{"steps":[{"op":"move","target":"One"}]}']
        self.check.side_effect = [dict(status="continue",evidence="Open"),
                                  dict(status="revise",evidence="Number button is called One"),
                                  dict(status="satisfied",evidence="Mouse on One")]
        self.input.side_effect = [self.input.return_value, ToolError("No button","observe"),self.input.return_value]
        state = self.s.engine.run(self.task_id)
        self.assertEqual(state["status"],"completed")
        self.assertIn("Number button is called One",self.model.call_args.args[0])

    def test_no_early_search_question(self):
        with self.assertRaises(ToolError):
            decode('{"question":"Where should I search for the intranet?"}',dict(self.task,objective="Search for intranet"))

    def test_active_probe_never_searches_or_types(self):
        from core import whatsapp_desktop as wa
        task = self.s.command_task("What is the current WhatsApp chat?")
        self.model.return_value = '{"steps":[{"op":"whatsapp_search","target":"@active"}]}'
        self.check.return_value = dict(status="satisfied",evidence="Test header")
        with patch.object(wa,"read_current_chat",return_value="Sample") as probe, \
                patch.object(wa,"resolve_contact") as search:
            result = self.s.engine.run(task["id"])
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["screen"]["chat"], "Sample")
        probe.assert_called_once()
        search.assert_not_called()
        self.input.assert_not_called()

    def test_search_navigation_binds_result_to_user_request(self):
        task = dict(self.task,objective="Open intranet website",
                    screen={"handle":1,"links":{"1":{"title":"Campus","host":"intranet.example.edu"}}})
        raw = '{"steps":[{"op":"open_result","target":"1"}]}'
        self.assertEqual(decode(raw,task)["actions"][0]["args"]["target"],"1")
        with self.assertRaises(ToolError):
            decode(raw,dict(task,objective="Search for intranet"))
        with self.assertRaises(ToolError):
            decode(raw.replace('"1"','"2"'),task)

    def test_intranet_exception_is_limited_to_browser_navigation(self):
        from core.agent.windows_input import validate_browser_destination
        from core.agent.research import public_address
        address = "https://intranet.example.edu/"
        with patch("socket.getaddrinfo",return_value=[(0,0,0,0,("172.20.4.1",443))]):
            validate_browser_destination(address,"intranet")
            for url,q in [(address,"weather"),("https://unrelated.example.edu","intranet")]:
                with self.assertRaises(ToolError):
                    validate_browser_destination(url,q)
            with self.assertRaises(ToolError):
                public_address(address)
        for ip in ("127.0.0.1","169.254.169.254","::1"):
            with patch("socket.getaddrinfo",return_value=[(0,0,0,0,(ip,443))]):
                with self.assertRaises(ToolError):
                    validate_browser_destination(address,"intranet")

    def test_empty_chat_returns_answer_without_typing(self):
        with patch("core.whatsapp_desktop.read_current_chat",return_value=None):
            result = self.s._search_chat(self.task,{"name":"@active"})
        self.assertTrue(result.data["screen"]["welcome"])
        self.assertIn("No WhatsApp chat", result.summary)
        self.input.assert_not_called()
