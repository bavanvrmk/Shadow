"""No real desktop operations or network requests in these tests."""
import json
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from core.agent import window_layout as layout
from core.agent.desktop_plan import decode
from core.agent.registry import Result, ToolError
from core.agent.service import Service

COMMAND = "Open WhatsApp and Spotify and place them side by side."


class WindowLayoutTests(TestCase):
    def test_geometry_includes_taskbar_offsets_and_odd_pixels(self):
        work = (-1537, 40, 0, 911)
        self.assertEqual(layout.rectangles(work, "columns", 2),
                         [(-1537,40,-769,911),(-769,40,0,911)])
        self.assertEqual(layout.rectangles(work, "rows", 2),
                         [(-1537,40,0,475),(-1537,475,0,911)])
        self.assertEqual(layout.rectangles(work, "right", 1), [(-769,40,0,911)])
        self.assertEqual(layout.rectangles((0,0,1200,800),"grid",4),
                         [(0,0,600,400),(600,0,1200,400),(0,400,600,800),(600,400,1200,800)])

    def test_minimum_width_and_impossible_layout(self):
        self.assertEqual(layout.rectangles((0,0,1920,1140),"columns",2,[(0,0),(1000,0)]),
                         [(0,0,920,1140),(920,0,1920,1140)])
        self.assertEqual(layout.divisions(0,1500,[0,700,0]),[0,400,1100,1500])
        with self.assertRaises(ToolError):
            layout.rectangles((0,0,1200,900),"columns",2,[(500,0),(1000,0)])

    def test_variations_and_negative_requests(self):
        for text in [COMMAND,"Can you put Excel on the left and Edge on the right?",
                     "Place Paint next to Notepad.", "Snap Spotify to the left.",
                     "Please split the screen between Calculator and Word.",
                     "Stack Edge above Notepad", "Tile Paint, Edge and Notepad in a grid",
                     "Launch Whats App and Spotify side-by-side", "I want Slack alongside Teams"]:
            self.assertTrue(layout.requested(text), text)
        for text in ["How do I tile windows?", "Open WhatsApp", "Don't open Paint next to Edge",
                     "Type 'put WhatsApp beside Spotify'", "Open Paint and type side by side",
                     "Move the cursor to the right", "Show me a picture of two cats side by side",
                     "Open WhatsApp and send the words split screen"]:
            self.assertFalse(layout.requested(text), text)

    def test_explicit_positions_override_mention_order(self):
        request = "Put Edge on my right and Notepad on my left."
        layout.validate(request, "columns", ["Notepad","Edge"])
        with self.assertRaises(ToolError):
            layout.validate(request, "columns", ["Edge","Notepad"])
        with self.assertRaises(ToolError):
            layout.validate("Snap Paint to the left", "right", ["Paint"])

    def test_native_position_rebalances_and_restores_on_fit_failure(self):
        api, gui, process, flags = Mock(), Mock(), Mock(), Mock()
        api.GetMonitorInfo.return_value = {"Work":(0,0,1920,1140)}
        gui.IsWindow.return_value = gui.IsWindowVisible.return_value = True
        gui.IsIconic.return_value = False
        gui.GetWindowPlacement.return_value = (0,1,(0,0),(0,0),(0,0,800,600))
        process.GetWindowThreadProcessId.side_effect = lambda h: (0,h+100)
        windows = [{"handle":1,"pid":101},{"handle":2,"pid":102}]
        bounds = {}
        minimum = [0,1000]
        def move(handle,box):
            x,y,r,b = box
            bounds[handle] = x,y,max(r,x+minimum[handle-1]),b
        modules = dict(win32api=api,win32gui=gui,win32process=process,win32con=flags)
        with (patch.dict(sys.modules,modules),patch.object(layout,"move",side_effect=move) as mover,
              patch.object(layout,"visible_bounds",side_effect=bounds.get),patch("time.sleep")):
            result = layout.position(windows,"columns",lambda:False)
            self.assertEqual(result,[(0,0,920,1140),(920,0,1920,1140)])
            self.assertEqual(mover.call_count,4)
            gui.SetWindowPlacement.assert_not_called()
            minimum[0] = 1100
            with self.assertRaises(ToolError):
                layout.position(windows,"columns",lambda:False)
            self.assertEqual(gui.SetWindowPlacement.call_count,2)
            mover.reset_mock()
            with self.assertRaises(ToolError):
                layout.position(windows,"columns",lambda:True)
            process.GetWindowThreadProcessId.side_effect = lambda h: (0,999)
            with self.assertRaises(ToolError):
                layout.position(windows,"columns",lambda:False)
            mover.assert_not_called()

    def test_reject_partial_fake_or_extra_actions(self):
        state = dict(objective=COMMAND, completed=[],goals=[],replans=0)
        good = dict(op="arrange",target="columns",apps=["WhatsApp","Spotify"])
        for steps in [[dict(good, apps=["Paint","Spotify"])], [dict(good, apps=["Spotify","spotify"])],
                      [dict(good,target="rows")],[dict(good,target="left",apps=["Spotify"])],
                      [dict(good,apps="WhatsApp,Spotify")], [dict(good,apps=["WhatsApp",123])],
                      [dict(op="open",target="WhatsApp"),dict(op="key",target="win+left")],
                      [good,dict(op="click",target="Send")], [dict(op="reply",target="Done")]]:
            with self.subTest(steps=steps), self.assertRaises(ToolError):
                decode(json.dumps({"steps":steps}),state)
        with self.assertRaises(ToolError):
            decode(json.dumps({"steps":[good]}),dict(state,objective="Are you listening?"))

    def test_follow_up_uses_an_isolated_layout_and_native_evidence(self):
        model = Mock(return_value=json.dumps({"steps":[dict(op="arrange",target="columns",
                                                             apps=["WhatsApp","Spotify"])]}))
        verifier = Mock()
        with TemporaryDirectory() as folder:
            service = Service(folder, desktop_model=model, visual_verifier=verifier)
            service.engine.notify = Mock()
            prior = service.command_task("Am I audible?",voice=True)
            service._threads[prior["id"]].join(5)
            with patch.object(layout,"arrange",return_value=Result("Placed",evidence=[
                    {"handle":1,"bounds":[0,0,920,1140]}, {"handle":2,"bounds":[920,0,1920,1140]}
            ])) as arrange:
                second = service.command_task(COMMAND, voice=True, reply_to=prior["id"])
                service._threads[second["id"]].join(5)
                state = service.store.get(second["id"])
                self.assertEqual(state["status"],"completed",state["unresolved"])
                self.assertEqual([x["tool"] for x in state["plan"]],["arrange_windows"])
                self.assertEqual(arrange.call_args.args[:3],(COMMAND,"columns",["WhatsApp","Spotify"]))
                self.assertNotIn("conversation",state)
                self.assertNotIn("Am I audible?",model.call_args.args[0])
                self.assertEqual(len(state["evidence"]),2)
                verifier.assert_not_called()
