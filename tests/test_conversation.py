"""No user audio, desktop input or live providers required."""
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from core.agent.conversation import local_reply, route, weights
from core.agent.service import Service
from core.agent.registry import ToolError
from core.agent.desktop_plan import decode
from core.speech import AddressGate
from scripts.train_conversation import dataset, train_classifier


class ConversationTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.model = Mock()
        self.service = Service(folder.name, desktop_model=self.model)
        self.service.engine.notify = Mock()

    def ask(self, text, prior=None, voice=True):
        task = self.service.command_task(text, voice=voice, reply_to=prior)
        self.service._threads[task["id"]].join(5)
        state = self.service.store.get(task["id"])
        self.assertEqual(state["status"], "completed", state["unresolved"])
        self.assertEqual(state["category"], "answer")
        self.assertEqual([s["tool"] for s in state["plan"]], ["answer"])
        return task["id"], state["observations"][-1]["summary"]

    def test_wake_word_and_spoken_response_without_desktop_or_model(self):
        text = AddressGate().accept("Shadow, am I audible?", 0, 1000)
        with patch("core.agent.vision.context") as context:
            self.service.live = True
            _, answer = self.ask(text)
            self.assertEqual(answer, "Yes, I can hear you.")
            context.assert_not_called()
        self.model.assert_not_called()

    def test_read_only_tools_bypass_vision_and_model(self):
        from core.agent.quick_answers import resolve
        with patch("core.agent.vision.context") as context:
            self.service.live = True
            for request, expected in [
                    ("Calculate 0.1 plus 0.2", "0.3"),
                    ("What is 17 percent of 250?", "42.5"),
                    ("What is 1 divided by 3?", "1/3"),
                    ("What time is it?", ":"),
                    ("What is today's date?", ",")]:
                self.assertIn(expected, self.ask(request)[1])
            self.model.assert_not_called()
            context.assert_not_called()
        for request in ["What time is it in Tokyo?", "Calculate 4+5 and type it",
                        "What time is my class?", "Open calculator", "What is 4+5*6?"]:
            self.assertIsNone(resolve(request))

    def test_different_mic_checks_and_greetings(self):
        for text in ["Hey Shadow, can you hear me now?", "Am I audible to you?",
                     "Are you able to hear me?", "Is my microphone working?", "Mike check.",
                     "Am I sounding clear?", "Do I sound clear?", "Can you hear me loud and clear?",
                     "Are you listening?", "Can u hear me?", "Is my voice coming through?"]:
            with self.subTest(text=text):
                self.assertEqual(route(text),"mic")
                self.assertIn("I can hear you", local_reply(text, True))
        for text in ("Hi Shadow", "Hello!", "How are you?", "Who are you?", "Thanks."):
            self.assertTrue(local_reply(text,True),text)
        _, answer = self.ask("Am I audible?", voice=False)
        self.assertIn("text",answer)
        self.assertNotIn("I can hear you",answer)
        self.model.assert_not_called()

    def test_do_not_assume_calls_other_speakers_or_desktop_requests(self):
        for text in ["Does Alex hear me?", "Can others hear me?", "Am I audible on Zoom?",
                     "Is my microphone working in Teams?", "Do I sound like a robot?",
                     "Tell Alex can you hear me?", "Can you hear my last command?",
                     "Are others able to hear me?", "Am I audible to the audience?",
                     "What does audible mean?", "Why can't I hear you?", "How does sound travel?"]:
            self.assertNotEqual(route(text),"mic",text)
        for text in ["Send Alex 'am I audible?'", "Open Notepad and type how are you",
                     "What's my next class?", "Read my timetable", "Check for cancelled classes",
                     "Which chat is active?", "Play music", "Turn off my mic", "Call Mike",
                     "Open intranet website", "Search for can you hear me", "Recalibrate voice"]:
            self.assertFalse(route(text),text)

    def test_context_and_read_only_reply(self):
        self.model.side_effect = ['{"reply":"What happened today?"}',
                                  '{"reply":"That sounds like a rough exam."}']
        first, _ = self.ask("I feel stressed today.")
        self.assertIn("rough exam",self.ask("I had a really hard exam.",first)[1])
        last = self.model.call_args.args[0]
        self.assertIn("What happened today?",last)
        self.assertIn("I feel stressed today",last)
        self.assertIn("really hard exam",last)
        self.assertEqual(self.model.call_count,2)

    def test_switch_from_answer_to_app_only_without_exposing_conversation(self):
        from core.agent.registry import Result
        from core.agent.conversation import requested_app
        prior, _ = self.ask("Am I audible?")
        handler = self.service.registry.get("input").handler = Mock(
            return_value=Result("Focused WhatsApp", evidence=[{"handle":44}]))
        self.model.return_value = '{"steps":[{"op":"open","target":"WhatsApp"}]}'
        t = self.service.command_task("Open WhatsApp.", voice=True, reply_to=prior)
        self.service._threads[t["id"]].join(5)
        state = self.service.store.get(t["id"])
        self.assertEqual(state["status"], "completed", state["unresolved"])
        self.assertNotIn("conversation",state)
        self.assertNotIn("audible",self.model.call_args.args[0])
        self.assertEqual(handler.call_args.args[1],{"op":"open","target":"WhatsApp"})
        for text, target in (("Please launch Spotify","spotify"),
                             ("Could you please open my Whats App?","whatsapp"),
                             ("Switch to Visual Studio Code","visual studio code"),
                             ("Bring up Calculator for me","calculator")):
            self.assertEqual(requested_app(text),target)
        for text in ("Don't open WhatsApp", "How do I open WhatsApp?", "Open it",
                     "Open WhatsApp and send hello", "Start a story", "He said open WhatsApp"):
            self.assertIsNone(requested_app(text),text)
        for raw in ('{"steps":[{"op":"open","target":"Paint"}]}',
                    '{"steps":[{"op":"open","target":"WhatsApp"},{"op":"key","target":"Enter"}]}',
                    '{"steps":[{"op":"whatsapp_send","target":"Someone","text":"Hi"}]}'):
            with self.assertRaises(ToolError):
                decode(raw,state)

    def test_planner_can_answer_without_an_action_or_replaying_the_previous_answer(self):
        self.model.side_effect = ['{"steps":[{"op":"reply","target":"Air scatters blue light."}]}',
                                  '{"reply":"Short wavelengths scatter more."}']
        first, reply = self.ask("Why is the sky blue?")
        self.assertEqual(reply,"Air scatters blue light.")
        self.assertIn("wavelengths",self.ask("Why?",first)[1])

    def test_mixed_outputs_and_steps_are_rejected(self):
        state = dict(objective="Tell me a joke",guided=True,observations=[],completed=[],
                     goals=[],unresolved=[],replans=0)
        with self.assertRaises(ToolError):
            decode('{"steps":[{"op":"reply","target":"Okay"},{"op":"open","target":"Paint"}]}',state)
        from core.agent.conversation import respond
        self.model.return_value = '{"reply":"Okay","steps":[{"op":"open","target":"Paint"}]}'
        with self.assertRaises(ToolError):
            respond(state, self.model, lambda:False)

    def test_reproducible_training_set_and_shipped_weights(self):
        training, held_out = dataset()
        self.assertEqual(len({s for s,_ in training}), 10000)
        self.assertTrue(set(s for s,_ in training).isdisjoint(s for s,_ in held_out))
        self.assertEqual(train_classifier(training), weights())
