"""Antigravity CLI integration tests without account or network access."""
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from core.agent.schemas import PLAN
from core.agent.service import Service
from core.llm_client import LLMClient
from core.vision_grounding import VisionGrounder


def success(**fields):
    event = {"event": "result", "result": {"status": "SUCCESS", **fields}}
    return subprocess.CompletedProcess([], 0, stdout=json.dumps(event))


class StandbyTests(unittest.TestCase):
    @patch.dict("os.environ", ANTIGRAVITY_MODEL="")
    def test_fast_response_uses_one_worker_and_slow_response_uses_backup(self):
        from core.agent.antigravity import FastPlanner
        from unittest.mock import Mock
        import threading
        planner = FastPlanner()
        self.assertEqual(planner.primary.model, "gemini-helium-low")
        planner.primary = Mock(return_value='{"question":"Which app?"}')
        planner.backup = Mock(return_value='{"question":"Which file?"}')
        self.assertIn("Which app",planner("test"))
        planner.backup.assert_not_called()
        planner.delay = .025
        release = threading.Event()
        def wait(prompt, register):
            release.wait(2)
            return '{"question":"Late response"}'
        planner.primary.side_effect = wait
        try:
            self.assertIn("Which file",planner("test"))
        finally:
            release.set()

    @patch.dict("os.environ", ANTIGRAVITY_MODEL="")
    def test_cancellation_terminates_outstanding_request(self):
        from core.agent.antigravity import FastPlanner
        from core.agent.registry import ToolError
        from unittest.mock import Mock
        import threading
        planner = FastPlanner()
        registered, release = threading.Event(), threading.Event()
        process = Mock()
        process.poll.return_value = None
        def waiting(prompt, register):
            register(process)
            registered.set()
            release.wait(2)
            return '{"question":"late"}'
        planner.primary = waiting
        planner.backup = Mock()
        try:
            with self.assertRaisesRegex(ToolError, "stopped"):
                planner("test", stopped=registered.is_set)
            process.terminate.assert_called_once()
            planner.backup.assert_not_called()
        finally:
            release.set()

    def test_explicit_model_pins_both_planning_and_retry(self):
        from core.agent.antigravity import FastPlanner
        with patch.dict("os.environ",ANTIGRAVITY_MODEL="model-of-choice"):
            planner = FastPlanner()
            self.assertEqual(planner.primary.model, "model-of-choice")
            self.assertIsNone(planner.backup)

    @patch("core.agent.antigravity._executable", return_value="agy")
    @patch("core.agent.antigravity.subprocess.Popen")
    def test_spawn_omits_effort_low_for_non_low_models(self, popen, executable):
        from core.agent.antigravity import _spawn
        _spawn(".", "gemini-4-hydrogen-high")
        high_args = popen.call_args.args[0]
        self.assertNotIn("--effort", high_args)
        self.assertEqual(high_args[high_args.index("--model") + 1], "gemini-4-hydrogen-high")
        _spawn(".", "gemini-helium-low")
        low_args = popen.call_args.args[0]
        self.assertEqual(low_args[low_args.index("--effort") + 1], "low")

    def test_returns_final_result_before_process_exit(self):
        import io
        import threading
        from unittest.mock import Mock
        from core.agent.antigravity import Standby
        worker = Mock()
        worker.poll.return_value = None
        worker.stdin = io.StringIO()
        worker.stdout = io.StringIO('{"event":"step_update"}\n' + success(response="ready").stdout + "\n")
        done = threading.Event()
        worker.wait.side_effect = lambda **kw: done.wait(2)
        planner = Standby()
        planner.worker = worker
        with patch.object(planner, "warm"):
            try:
                self.assertEqual(planner("hello"), "ready")
                self.assertFalse(done.is_set())
                worker.communicate.assert_not_called()
            finally:
                done.set()


@patch.dict("os.environ", ANTIGRAVITY_MODEL="test-model", AGENT_STRUCTURED_OUTPUT="1")
@patch("core.llm_client._executable", return_value="agy")
@patch("core.llm_client.subprocess.run")
class AntigravityTests(unittest.TestCase):
    def test_screenshot(self, run, executable):
        def inspect(args, **options):
            folder = Path(options["cwd"])
            self.assertEqual((folder / "screen1.jpg").read_bytes(), b"abc")
            prompt = json.loads(options["input"])["message"]["content"]
            self.assertIn("@screen1.jpg", prompt)
            self.assertIn("Locate: Save", prompt)
            self.assertIn("bounding_box", prompt)
            self.assertNotIn("Save", str(args))
            self.assertNotIn("GEMINI_API_KEY", options["env"])
            self.assertIn("command(*)", args[args.index("--settings") + 1])
            self.assertEqual(args[args.index("--model") + 1], "test-model")
            return success(response="answer")

        run.side_effect = inspect
        messages = VisionGrounder().build_prompt("Save", "YWJj")
        result = LLMClient().chat_completion(messages)
        self.assertEqual(result["choices"][0]["message"]["content"], "answer")
        self.assertFalse(Path(run.call_args.kwargs["cwd"]).exists())

    def test_plan_schema(self, run, executable):
        run.return_value = success(response="extra text", structured_output={"category": "general"})
        output = Service._model([{"role": "system", "content": "Plan a local desktop assistant task."},
                                 {"role": "user", "content": "Example"}])
        args = run.call_args.args[0]
        self.assertEqual(json.loads(args[args.index("--json-schema") + 1]), PLAN)
        self.assertIn("read_file(*)", args[args.index("--settings") + 1])
        self.assertEqual(json.loads(output), {"category": "general"})

    def test_provider_errors_omit_sensitive_details(self, run, executable):
        run.return_value = subprocess.CompletedProcess([], 1, stderr="sensitive input")
        with self.assertRaises(RuntimeError) as error:
            LLMClient().check_connection()
        self.assertNotIn("sensitive input", str(error.exception))

    def test_timeout(self, run, executable):
        run.side_effect = subprocess.TimeoutExpired("agy", 10)
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            LLMClient().check_connection()
