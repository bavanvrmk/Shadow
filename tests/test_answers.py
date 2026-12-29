"""Personal context and spoken answer regressions. No live account or speech."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from unittest import TestCase
from unittest.mock import Mock, patch

from core import keywords
from core.agent.answers import answer, authorize, results
from core.agent.registry import ToolError
from core.agent.service import Service


class Answers(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        setting = patch.object(keywords, "FILE", self.root/"keywords.json")
        setting.start()
        self.addCleanup(setting.stop)
        self.file = self.root/"classes.txt"
        self.file.write_text("Friday 9 AM Physics")
        keywords.save({"My Timetable": str(self.file)})
        self.request = "Check MY timetable. What classes are on Friday?"

    def test_match_only_full_phrases_and_reread(self):
        self.assertEqual(keywords.matches(self.request), ["my timetable"])
        self.assertEqual(keywords.matches("copy my timetables"), [])
        self.assertEqual(keywords.read("my timetable", self.request), "Friday 9 AM Physics")
        self.file.write_text("")
        with self.assertRaisesRegex(ValueError, "empty"):
            keywords.read("my timetable", self.request)
        with self.assertRaises(ValueError):
            keywords.save({"alias":"relative.txt"})
        self.assertEqual(keywords.matches(self.request), ["my timetable"])

    def test_pdf_layout(self):
        from reportlab.pdfgen.canvas import Canvas
        path = self.root/"week.pdf"
        c = Canvas(str(path))
        c.drawString(40,750,"Friday")
        c.drawString(250,750,"Physics")
        c.save()
        keywords.save({"my timetable":str(path)})
        self.assertRegex(keywords.read("my timetable", self.request), r"Friday +Physics")
        with patch.object(keywords, "_extract", wraps=keywords._extract) as extract:
            self.assertIn("Physics", keywords.read("my timetable", self.request))
            extract.assert_not_called()
            c = Canvas(str(path))
            c.drawString(40,750,"Monday Chemistry")
            c.save()
            self.assertIn("Chemistry", keywords.read("my timetable", self.request))
            extract.assert_called_once()

    def test_planner_to_verified_answer(self):
        model = Mock(side_effect=[
                                  '{"answer":"Physics at nine.","quote":"9 AM Physics"}'])
        service = Service(self.root, desktop_model=model, visual_verifier=Mock(side_effect=AssertionError))
        service.engine.notify = Mock()
        task = service.command_task(self.request, voice=True)
        service._threads[task["id"]].join(5)
        state = service.store.get(task["id"])
        self.assertEqual(state["status"],"completed",state["unresolved"])
        self.assertEqual(state["observations"][-1]["summary"],"Physics at nine.")
        self.assertNotIn("Friday 9 AM Physics", json.dumps(state))
        model.assert_called_once()
        self.assertNotIn(str(self.file),model.call_args_list[0].args[0])
        self.assertIsNone(keywords.question_source("Read my timetable and type it in Word"))

    def test_followups_keep_source_and_refresh_evidence(self):
        model = Mock(side_effect=['{"answer":"Friday is Physics.","quote":"Physics"}',
                                  '{"answer":"Monday is Art.","quote":"Monday Art"}'])
        service = Service(self.root, desktop_model=model)
        service.engine.notify = Mock()
        first = service.command_task(self.request)
        service._threads[first["id"]].join(5)
        self.file.write_text("Friday Physics, Monday Art")
        second = service.command_task("What about Monday?", voice=True, reply_to=first["id"])
        service._threads[second["id"]].join(5)
        state = service.store.get(second["id"])
        self.assertEqual(state["status"],"completed",state["unresolved"])
        self.assertEqual(state["plan"][0]["tool"], "answer")
        prompt = model.call_args.args[0]
        self.assertIn("Friday is Physics.", prompt)
        self.assertIn("Monday Art", prompt)
        self.assertIn("What about Monday?", prompt)

    def test_voice_cancellation_question_switches_from_timetable_to_recent_chats(self):
        from core.agent.whatsapp_recent import Scan
        service = Service(self.root, desktop_model=Mock(return_value='{"answer":"Physics.","quote":"Physics"}'))
        service.engine.notify = Mock()
        first = service.command_task(self.request)
        service._threads[first["id"]].join(5)
        with patch("core.agent.whatsapp_recent.recent_classes",return_value=Scan(checked=4)) as read:
            second = service.command_task("Check for cancelled classes for today", voice=True,
                                          reply_to=first["id"])
            service._threads[second["id"]].join(5)
            state = service.store.get(second["id"])
            self.assertEqual(state["status"],"completed",state["unresolved"])
            read.assert_called_once()
            self.assertIn("4 chats", state["observations"][-1]["summary"])

    def test_no_unrequested_source_or_fabricated_quote(self):
        with self.assertRaises(ToolError):
            authorize("read my notes", "keyword", "my timetable")
        with self.assertRaises(ToolError):
            authorize("Read my notes", "whatsapp_updates", "recent")
        with self.assertRaises(ToolError):
            authorize("Check WhatsApp for class", "whatsapp_updates", "other")
        with self.assertRaises(ToolError):
            answer(dict(objective=self.request,guided=True), dict(op="keyword",target="my timetable"),
                   Mock(return_value='{"answer":"Cancelled.","quote":"cancelled"}'), lambda:False, threading.Lock())

    def test_single_topic_question_is_scoped(self):
        from core.agent.answers import direct_source
        self.assertEqual(direct_source("Open my WhatsApp and check for any updates regarding today's class."),
                         ("whatsapp_updates", "class"))
        self.assertIsNone(direct_source("Check WhatsApp for updates and send a message about class"))
        self.assertIsNone(direct_source("Check WhatsApp for updates on two topics"))
        self.assertIsNone(direct_source("Check updates on rent"))

    def test_whatsapp_sections_and_no_actions(self):
        def row(name, header=False):
            node=Mock(ControlTypeName="DataItemControl",Name=name)
            node.GetFirstChildControl.return_value.ControlTypeName="TextControl" if header else "DataItemControl"
            return node, 5
        auto=Mock()
        auto.WalkControl.return_value=[row("Contacts",True), row("Class Rep"),row("Messages",True),
                                      row("Class moved to noon"),row("Unrelated")]
        self.assertEqual(list(results(auto,Mock(),"class")),[("Message result","Class moved to noon")])
        with patch("core.agent.answers.whatsapp",return_value=[("Message result","Class moved to noon")]):
            result=answer(dict(objective="Check WhatsApp for class updates",guided=True),
                          dict(op="whatsapp_updates",target="class"),
                          Mock(return_value='{"answer":"Class moved to noon.","quote":"moved to noon"}'),
                          lambda:False, threading.Lock())
            self.assertEqual(result.summary,"Class moved to noon.")
            self.assertFalse(result.data)
