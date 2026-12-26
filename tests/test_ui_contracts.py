"""Isolated presentation and API contract checks; no desktop actions or model calls."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from core import config_manager, workflow_manager
from src.architecture import database_logger, roi_dashboard
from ui.theme import THEMES


class WorkspaceUIContracts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        database = str(Path(self.temp.name) / 'test.db')
        for module in (database_logger, workflow_manager, roi_dashboard):
            patcher = patch.object(module, 'DB_PATH', database)
            patcher.start()
            self.addCleanup(patcher.stop)
        for attribute, value in [('CONFIG_DIR', self.temp.name), ('CONFIG_FILE', str(Path(self.temp.name) / 'settings.json'))]:
            patcher = patch.object(config_manager, attribute, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        database_logger.init_db()
        self.client = TestClient(roi_dashboard.app)
        self.addCleanup(self.client.close)

    def test_all_pages_render_with_shared_navigation_and_dialog(self):
        for route in ('/', '/agent', '/workflows', '/settings'):
            with self.subTest(route=route):
                response = self.client.get(route)
                self.assertEqual(response.status_code, 200)
                self.assertIn('aria-current="page"', response.text)
                self.assertIn('id="command-dialog"', response.text)
                self.assertIn('prefers-reduced-motion', response.text)
                self.assertNotIn('fonts.googleapis.com', response.text)

    def test_recalibration_requires_local_action_and_desktop_acknowledgment(self):
        from core.event_bus import event_bus, EVENT_VOICE_RECALIBRATE
        self.assertIn('id="recalibrate-voice"', self.client.get("/settings").text)
        url = "/api/settings/recalibrate-voice"
        headers = {"X-Shadow-Action":"1"}
        with patch.object(event_bus, "emit") as emit:
            self.assertEqual(self.client.post(url).status_code, 403)
            self.assertEqual(self.client.post(url, headers={**headers, "origin":"https://example.org"}).status_code, 403)
            emit.assert_not_called()
            emit.side_effect = lambda key, future: future.set_result("Busy")
            self.assertEqual(self.client.post(url, headers=headers).status_code, 409)
            emit.side_effect = lambda key, future: future.set_result("")
            self.assertTrue(self.client.post(url, headers=headers).json()["ok"])
            self.assertEqual(emit.call_args.args[0], EVENT_VOICE_RECALIBRATE)

    def test_voice_input_modes_are_local_validated_and_persistent(self):
        from core.event_bus import event_bus, EVENT_VOICE_INPUT
        url = "/api/settings"
        headers = {"X-Shadow-Action":"1"}
        self.assertEqual(self.client.get(url).json()["voice_input"], "owner")
        with patch.object(event_bus, "emit") as emit:
            self.assertEqual(self.client.post(url,json={"voice_input":"anyone"}).status_code,403)
            for mode in (False, "unknown", None):
                self.assertEqual(self.client.post(url,json={"voice_input":mode},headers=headers).status_code,400)
            emit.assert_not_called()
            for mode in ("anyone", "off", "owner"):
                response = self.client.post(url,json={"voice_input":mode},headers=headers)
                self.assertEqual(response.status_code,200)
                emit.assert_called_with(EVENT_VOICE_INPUT, mode)
                self.assertEqual(self.client.get(url).json()["voice_input"],mode)
                html = self.client.get("/settings").text.split('id="voice-input"',1)[1].split("</select>",1)[0]
                self.assertIn(f'value="{mode}" selected',html)

    def test_private_keyword_and_voice_settings(self):
        from core import keywords
        path = Path(self.temp.name)/"sample.md"
        path.write_text("Thursday")
        payload = {"keywords":{"my timetable":str(path)}, "answer_voice":"off"}
        with patch.object(keywords,"FILE",path.with_suffix(".json")):
            self.assertEqual(self.client.post("/api/settings",json=payload).status_code,403)
            response = self.client.post("/api/settings",json=payload,headers={"X-Shadow-Action":"1"})
            self.assertEqual(response.status_code,200)
            self.assertEqual(keywords.load(),payload["keywords"])
            self.assertNotIn(str(path),config_manager.load_settings().values())
            html = self.client.get("/settings").text
            self.assertIn("my timetable", html)
            self.assertIn('value="off" selected',html)

    def test_antigravity_settings(self):
        html = self.client.get('/settings').text
        self.assertIn('Google Antigravity', html)
        self.assertNotIn('cfg-llama-url', html)
        url = '/api/settings/test-antigravity'
        self.assertEqual(self.client.post(url).status_code, 403)
        with patch.dict('os.environ', ANTIGRAVITY_CLI='missing-cli'):
            result = self.client.post(url, headers={'X-Shadow-Action': '1'})
            self.assertEqual(result.status_code, 502)
            self.assertIn('ANTIGRAVITY_CLI', result.json()['error'])

    def test_workflow_edit_preserves_uncommon_action_contract(self):
        response = self.client.post('/api/workflows', json={
            'name': 'UI contract', 'command': 'Do not execute',
            'steps': [{'action': 'custom_action', 'target': 'text <tag> "quoted"', 'description': 'Keep description'}],
        })
        self.assertEqual(response.status_code, 200)
        workflow_id = response.json()['id']
        workflow = self.client.get(f'/api/workflows/{workflow_id}').json()
        self.assertEqual(workflow['steps'][0]['action'], 'custom_action')
        saved = self.client.put(f'/api/workflows/{workflow_id}', json={'name': 'Edited', 'steps': workflow['steps']})
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()['workflow']['steps'][0]['description'], 'Keep description')
        self.assertEqual(self.client.delete(f'/api/workflows/{workflow_id}').status_code, 200)
        self.assertEqual(self.client.get(f'/api/workflows/{workflow_id}').status_code, 404)

    def test_log_notes_and_start_time_contract(self):
        task_id, started = database_logger.log_task_start('A <tag> task')
        database_logger.log_task_end(task_id, started, cloud_cost_saved_usd=0.01, notes='Actual trace')
        row = self.client.get('/api/stats').json()['logs'][0]
        self.assertEqual(row[7], 'Actual trace')
        log = self.client.get(f'/api/logs/{task_id}').json()
        self.assertIn('start_time', log)
        self.assertEqual(log['notes'], 'Actual trace')

    def test_theme_keys_remain_compatible(self):
        self.assertEqual(set(THEMES), {'neo_brutalist', 'retro_ivory', 'dark_brutalist'})
        required = set(THEMES['neo_brutalist'])
        for theme in THEMES.values():
            self.assertEqual(set(theme), required)


if __name__ == '__main__':
    unittest.main()
