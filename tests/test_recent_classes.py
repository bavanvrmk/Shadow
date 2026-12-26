from datetime import date, timedelta
from threading import Lock
from unittest import TestCase
from unittest.mock import Mock, patch

from core.agent import whatsapp_recent as recent
from core.agent.answers import answer, authorize, direct_source
from core.agent.registry import ToolError

TODAY = date(2026, 12, 24)
YESTERDAY = TODAY - timedelta(days=1)
QUESTION = "Check for cancelled classes for today"


class RecentClassesTests(TestCase):
    def test_read_only_routing(self):
        for question in (QUESTION, "Any class cancellations?", "Which lectures were called off?",
                         "Are there no labs today?", "Check WhatsApp for canceled classes",
                         "Is my class postponed today?", "Any classes off today?"):
            self.assertEqual(direct_source(question), ("class_updates","recent"), question)
        for request in ("Cancel my class", "Send Alex a message about cancelled classes",
                        "Check Gmail for cancelled classes", "Turn off class reminders",
                        "Find yesterday's cancelled flight"):
            with self.assertRaises(ToolError):
                authorize(request, "class_updates", "recent")

    def test_extract_dates_and_visible_message_text(self):
        auto, main = Mock(), Mock()
        def marker(text):
            return Mock(Name=text, ControlTypeName="TextControl", IsOffscreen=True), 7
        def row():
            return Mock(Name="", ControlTypeName="DataItemControl", IsOffscreen=False), 6
        auto.WalkControl.side_effect = [
            [marker("22/12/2026"), row(), marker("Yesterday"), row(), marker("Today"), row()],
            [marker("Old class cancelled")],
            [marker("Asha"), marker("No maths tomorrow"), marker("17:00")],
            [marker("Ravi"), marker("Class as usual"), marker("09:00")]]
        messages = list(recent.history(auto, main, TODAY))
        self.assertEqual(messages[1],(YESTERDAY,"Asha No maths tomorrow 17:00"))
        scan = recent.Scan()
        self.assertTrue(scan.collect("Study group",messages,TODAY))
        self.assertNotIn("Old class",scan.evidence())
        self.assertIn("2026-12-23 in Study group: Asha",scan.evidence())
        self.assertIn("2026-12-24 in Study group: Ravi",scan.evidence())

    def test_sidebar_and_group_identity_without_composer(self):
        auto, side = Mock(), Mock()
        row = Mock(ControlTypeName="DataItemControl", IsOffscreen=False)
        first = row.GetFirstChildControl.return_value
        first.ControlTypeName = "DataItemControl"
        cell = Mock(ControlTypeName="DataItemControl", Name="2 unread messages Lab Group 9:42 AM")
        auto.WalkControl.side_effect = [[(row,5)],[(cell,2)]]
        self.assertEqual(list(recent.rows(auto,side,TODAY)), [("Lab Group",TODAY,first)])
        main = Mock()
        main.BoundingRectangle.top = 100
        button = Mock(ControlTypeName="ButtonControl",IsOffscreen=False,Name="Group info Lab Group")
        button.BoundingRectangle.top = 105
        auto.WalkControl.side_effect = [[(button,4)],[(button,4)]]
        self.assertTrue(recent.header_matches(auto,main,"Lab Group"))
        self.assertFalse(recent.header_matches(auto,main,"Lab"))

    def test_scroll_across_people_and_back_in_history_never_type_or_search(self):
        auto, root, side, main = Mock(), Mock(), Mock(), Mock()
        def viewport(pos):
            area = Mock(VerticalScrollPercent=pos, VerticalViewSize=60)
            def move(x,y,waitTime):
                area.VerticalScrollPercent = y
            area.SetScrollPercent.side_effect = move
            return area
        sidebar, chat = viewport(0), viewport(100)
        group, person, old = [Mock(GetRuntimeId=Mock(return_value=[i])) for i in range(3)]
        pages = [[("Group",TODAY,group)],
                 [("Group",TODAY,group),("Asha",YESTERDAY,person),("Old",date(2026,11,1),old)]]
        with (patch.object(recent.wa,"sidebar",return_value=side),
              patch.object(recent.wa,"chat_panel",return_value=main),
              patch.object(recent.wa,"search") as search,
              patch.object(recent.wa,"point_and_click") as click,
              patch.object(recent,"unfiltered"),
              patch.object(recent,"scroll_area",side_effect=[sidebar,chat,sidebar,None]),
              patch.object(recent,"header_matches",return_value=True),
              patch.object(recent,"rows",side_effect=pages),
              patch.object(recent,"history",side_effect=[
                  [(TODAY,"Unrelated preview")],[(TODAY,"History lab called off today")],
                  [(YESTERDAY,"No maths tomorrow")]])):
            scan = recent.scan_chats(auto,root,TODAY,lambda:False)
        search.assert_not_called()
        self.assertEqual([c.args[2] for c in click.call_args_list],[group,person])
        self.assertEqual(scan.checked,2)
        self.assertIn("History lab called off",scan.evidence())
        self.assertIn("No maths tomorrow",scan.evidence())
        self.assertNotIn("Unrelated preview",scan.evidence())
        self.assertEqual((sidebar.VerticalScrollPercent,chat.VerticalScrollPercent),(100,0))

    def test_answer_dates_partial_coverage_and_empty_result(self):
        scan = recent.Scan(checked=2,partial=True)
        model = Mock(return_value='{"answer":"The lab is off today.","quote":"Lab cancelled tomorrow"}')
        with (patch.object(recent,"recent_classes",return_value=scan),
              patch("core.agent.answers.whatsapp") as search):
            def ask():
                return answer(dict(objective=QUESTION,guided=True),dict(op="class_updates",target="recent"),
                              model,lambda:False,Lock()).summary
            self.assertIn("couldn't verify", ask())
            model.assert_not_called()
            scan.collect("Group",[(YESTERDAY,"Lab cancelled tomorrow")],TODAY)
            response = ask()
            self.assertIn("The lab is off",response)
            self.assertIn("couldn't check everything",response)
            self.assertIn("Sent 2026-12-23",model.call_args.args[0])
            search.assert_not_called()
