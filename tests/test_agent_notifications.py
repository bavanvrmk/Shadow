import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from core.agent.service import Service


class AgentNotifications(unittest.TestCase):
    def test_workspace_uses_socket_port_and_task_deep_link(self):
        from core.agent import workspace
        with tempfile.TemporaryDirectory() as folder, patch.object(workspace, 'ADDRESS_FILE', Path(folder)/'url.txt'), patch.dict('os.environ', {'AGENT_WORKSPACE_URL': ''}):
            workspace.register_workspace(('127.0.0.1', 8001))
            self.assertEqual(workspace.task_url('abc123'), 'http://127.0.0.1:8001/agent?task=abc123')
            workspace.register_workspace(('evil.example', 8000))
            self.assertIn(':8001/', workspace.task_url('abc123'))
            with patch.dict('os.environ', {'AGENT_WORKSPACE_URL': 'http://localhost:9000'}):
                self.assertEqual(workspace.task_url('abc123'), 'http://localhost:9000/agent?task=abc123')

    def test_actual_failure_still_emits_error(self):
        with patch('core.event_bus.event_bus.emit') as emit:
            Service._notify(dict(id='abc123', objective='Open document', status='failed', completed=[], goals=[]))
            self.assertEqual(emit.call_args.args[0], 'task:failed')

    def test_diagnostics_are_not_forwarded_to_spotlight(self):
        for status in ("failed", "uncertain", "needs_input"):
            with self.subTest(status=status), patch("core.event_bus.event_bus.emit") as emit:
                Service._notify(dict(id="1",objective="Example",status=status,completed=[],goals=[],
                                     unresolved=["private internal exception"]))
                self.assertNotIn("private internal exception",str(emit.call_args_list))

    def test_review_states_are_not_failures(self):
        for status in ('awaiting_approval', 'needs_input', 'paused', 'cancelled', 'uncertain'):
            with self.subTest(status=status), patch('core.event_bus.event_bus.emit') as emit:
                Service._notify(dict(id='abc123', objective='Open document', status=status, completed=[], goals=[]))
                events = [call.args[0] for call in emit.call_args_list]
                self.assertNotIn('task:failed', events)
                self.assertIn('task:status', events)


if __name__ == '__main__':
    unittest.main()
