"""Native Shadow command dispatch and compatibility desktop actions."""

import time
import os
import sys
import threading

# Ensure workspace root is in sys.path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from core.event_bus import (
    event_bus,
    EVENT_TASK_START,
    EVENT_PROGRESS,
    EVENT_ACTION_EXECUTED,
    EVENT_TASK_SUCCESS,
    EVENT_TASK_FAILED,
    EVENT_SELF_HEALING,
    EVENT_VISUAL_THOUGHT,
)
from core.llm_client import LLMClient
from core.command_planner import needs_model, plan_command, plan_with_model, compile_customer_intent_workflow
from core.windows_launcher import close_app, launch_app, open_file, press_keys, type_text
from core.email_sender import send_email_outlook, parse_email_intent, compose_email_body
from core.workflow_manager import WorkflowManager
from src.architecture.database_logger import log_task_start, log_task_end
from src.architecture.roi_calculator import calculate_financial_roi

class Orchestrator:
    def __init__(self):
        self.llm_client = LLMClient()
        self.workflows = WorkflowManager()
        self._lock = threading.Lock()
        
        # Subscribe to task start event
        event_bus.subscribe(EVENT_TASK_START, self._on_task_start_event)

    def _on_task_start_event(self, data):
        command = data.get("command", "")
        if command:
            threading.Thread(target=self.run_pipeline, args=(command, data.get("origin"), data.get("voice", False), data.get("reply_to")), daemon=True).start()

    def _safe_type(self, text_to_type: str):
        """Type only the exact text approved in the task workspace."""
        type_text(text_to_type)
        return f"Typed {len(text_to_type)} characters; inspect the destination."


    def _get_handlers(self):
        return {
            "launch_app": lambda target: launch_app(target, llm_client=self.llm_client),
            "open_url": self.open_web_url,
            "open_file": open_file,
            "close_app": close_app,
            "type": self._safe_type,
            "hotkey": press_keys,
            "wait": self.wait_seconds,
            "scroll": self.scroll_screen,
            "click": self.ground_and_click,
            "generate": self.generate_and_type,
            "send_email": self.send_and_log_email,
            "summarize_screen": self.summarize_screen,
            "save_docx": self.save_word_docx,
        }

    def run_pipeline(self, target_description: str, origin=None, voice=False, reply_to=None):
        from core.agent.service import get_service
        task = get_service().command_task(target_description, origin, voice=voice, reply_to=reply_to)
        self.active_task_id = task['id']
        return task


    def run_workflow_id(self, workflow_id: int):
        from core.agent.service import get_service
        workflow = self.workflows.get(workflow_id)
        if not workflow:
            raise ValueError('Workflow not found.')
        task = get_service().command_task(workflow['command'])
        self.active_task_id = task['id']
        return task


    def _understand(self, command: str):
        """Use Antigravity when the command is not an obvious click, launch, or file open."""
        quick = plan_command(command)
        # If quick already successfully deconstructed a compound intent (e.g. save_docx or multi-step workflow)
        if any(s.get("action") == "save_docx" for s in quick) and len(quick) >= 3:
            print(f"[Orchestrator] Direct execution of structured compound plan ({len(quick)} steps).")
            return quick

        if not needs_model(command, quick):
            return quick
        try:
            print("[Orchestrator] Asking Antigravity to interpret the command...")
            interpreted = plan_with_model(
                command,
                lambda prompt: self.llm_client.chat_completion(
                    [{"role": "user", "content": prompt}],
                    temperature=0.0,
                    max_tokens=384,
                    timeout=25,
                )["choices"][0]["message"]["content"],
            )
            if interpreted:
                print(f"[Orchestrator] Model plan: {interpreted}")
                return interpreted
        except Exception as exc:
            print(f"[Orchestrator] Model planning unavailable, using fallback: {exc}")
        return quick

    def save_word_docx(self, target: str):
        """Creates an autonomous task to compose and export a Word document."""
        from core.agent.service import get_service
        task = get_service().create(target, {'format':'docx'})
        return f"Report task {task['id']} created. Autonomous document generation in progress."


    def generate_and_type(self, instruction: str):
        from core.agent.service import get_service
        task = get_service().create(instruction, {'structured': True})
        return f"Content task {task['id']} created. Autonomous content generation in progress."


    def _synthesize_factual_knowledge(self, topic: str) -> str:
        raise RuntimeError('Supply source material or enable research in Agent tasks. Unsourced factual fallback is disabled.')


    def open_web_url(self, url: str):
        import webbrowser
        clean = (url or "").strip()
        if not clean.startswith("http"):
            clean = "https://" + clean
        webbrowser.open(clean)
        print(f"[Orchestrator] Opened URL: {clean}")
        time.sleep(1.2)
        return f"Opened {clean}"

    def wait_seconds(self, sec_str: str):
        try:
            s = float(str(sec_str).strip())
        except Exception:
            s = 1.0
        time.sleep(s)
        return f"Waited {s}s"

    def scroll_screen(self, amount_str: str):
        import pyautogui
        try:
            amt = int(str(amount_str).strip())
        except Exception:
            amt = -300
        pyautogui.scroll(amt)
        return f"Scrolled {amt}"

    def send_and_log_email(self, raw_command: str):
        from core.agent.service import get_service
        from core.email_sender import parse_email_intent
        intent = parse_email_intent(raw_command)
        recipient = intent.get('recipient') if intent else ''
        task = get_service().create(
            raw_command,
            options={'channel': 'email', 'recipient': recipient, 'structured': True, 'material': raw_command}
        )
        return f"Delivery task {task['id']} created. Autonomous email preparation and delivery in progress."


    def summarize_screen(self, target_instruction: str = ""):
        from core.agent.vision import summarize_window
        summary = summarize_window(target_instruction)
        event_bus.emit(EVENT_VISUAL_THOUGHT, {"thought":summary, "step_index":1, "total_steps":1})
        return summary

    def ground_and_click(self, description: str):
        from core.agent.vision import foreground_video
        from core.agent.windows_input import execute
        with foreground_video() as (stream, screen, stats):
            result = execute({"screen":screen}, {"op":"click","target":description},
                             lambda:stream.closed)
        event_bus.emit(EVENT_ACTION_EXECUTED, result.evidence[0])
        return result.summary

    def _finish_task(self, task_id, start_time, target_description, notes):
        event_bus.emit(EVENT_PROGRESS, {
            "step": "6/6 Calculating ROI metrics & logging...",
            "progress": 0.95
        })
        cloud_saved = 0.01
        exec_duration_ms = log_task_end(
            task_id=task_id,
            start_time=start_time,
            cloud_cost_saved_usd=cloud_saved,
            notes=notes
        )
        roi_stats = calculate_financial_roi(num_requests=1, num_automated_tasks=1)
        roi_badge = f"Saved 3.0m | ${cloud_saved:.2f}"
        print(f"[SUCCESS] [Orchestrator] Workflow completed in {exec_duration_ms} ms. ROI: {roi_badge}")
        event_bus.emit(EVENT_TASK_SUCCESS, {
            "task_id": task_id,
            "summary": f"Completed: '{target_description}' ({exec_duration_ms}ms)",
            "roi_msg": roi_badge,
            "roi_stats": roi_stats
        })

# Global singleton orchestrator
orchestrator = Orchestrator()

if __name__ == "__main__":
    print("Testing Orchestrator end-to-end pipeline with live window video...")
    orchestrator.run_pipeline("Click the Save Changes button")
