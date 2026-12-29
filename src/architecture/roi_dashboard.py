
"""
ROI Dashboard & Analytics Module (Member 4 Architecture Deliverable)
FastAPI web interface rendering real-time execution logs, cumulative cloud cost savings,
and live ROI calculations with auto-refresh.
"""

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
import sqlite3
import os
import sys
import threading

# Ensure root workspace is in sys.path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from src.architecture.roi_calculator import calculate_financial_roi
from src.architecture.database_logger import DB_PATH, init_db

app = FastAPI(title="Shadow Automator - Live ROI & Compliance Dashboard")
from starlette.middleware.trustedhost import TrustedHostMiddleware
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1','localhost','testserver','[::1]'])
from core.agent.api import router as agent_router, require_local_action
app.include_router(agent_router)

@app.middleware('http')
async def remember_agent_workspace(request: Request, call_next):
    response = await call_next(request)
    if response.status_code == 200 and request.url.path in ('/agent', '/api/agent/tasks'):
        from core.agent.workspace import register_workspace
        register_workspace(request.scope.get('server'))
    return response

# Ensure DB exists
init_db()

template_dir = os.path.join(os.path.dirname(__file__), "templates")
os.makedirs(template_dir, exist_ok=True)
template_file = os.path.join(template_dir, "dashboard.html")

# Configure Jinja2 templates directory
templates = Jinja2Templates(directory=template_dir)

@app.get('/agent', response_class=HTMLResponse)
async def agent_page(request: Request):
    from core.config_manager import load_settings
    return templates.TemplateResponse(request=request, name='agent.html',
                                      context={'request':request, 'settings':load_settings()})

def get_stats_data():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT * FROM execution_logs ORDER BY id DESC LIMIT 100")
        logs = cursor.fetchall()
        cursor.execute("SELECT COUNT(*) FROM execution_logs WHERE status='completed'")
        num_tasks = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM execution_logs WHERE status='failed'")
        failed_tasks = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM execution_logs WHERE status='running'")
        running_tasks = cursor.fetchone()[0]
        cursor.execute("SELECT AVG(execution_time_ms) FROM execution_logs WHERE execution_time_ms IS NOT NULL AND status='completed'")
        avg_time = cursor.fetchone()[0] or 0
    except Exception:
        logs = []
        num_tasks = 0
        failed_tasks = 0
        running_tasks = 0
        avg_time = 0
    finally:
        conn.close()

    roi_data = calculate_financial_roi(num_requests=num_tasks, num_automated_tasks=num_tasks)
    stats_summary = {
        "total_executions": len(logs),
        "completed_count": num_tasks,
        "failed_count": failed_tasks,
        "running_count": running_tasks,
        "avg_duration_ms": round(avg_time, 1)
    }
    return logs, roi_data, stats_summary

@app.get("/", response_class=HTMLResponse)
async def read_dashboard(request: Request):
    from core.config_manager import load_settings
    logs, roi_data, stats_summary = get_stats_data()
    from core.llm_client import model_name
    settings = load_settings()
    settings["vision_model_name"] = model_name()
    from core import keywords
    settings["keywords"] = keywords.load()
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "request": request, 
            "logs": logs,
            "roi": roi_data,
            "stats": stats_summary,
            "settings": settings
        }
    )

@app.get("/api/stats", response_class=JSONResponse)
async def api_stats():
    logs, roi_data, stats_summary = get_stats_data()
    return {
        "logs": logs,
        "roi": roi_data,
        "stats": stats_summary
    }

@app.get("/api/system", response_class=JSONResponse)
async def api_system():
    from core.llm_client import model_name
    return {
        "model_name": model_name(),
        "provider": "Google Antigravity",
        "redaction_engine": "OpenCV Regex Masking (100% Offline)",
        "privacy_level": "Cloud inference via Google",
        "platform": "Windows 10/11 (DPI-Aware)"
    }

@app.get("/api/logs/{log_id}", response_class=JSONResponse)
async def api_get_log(log_id: int):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    row = cursor.execute("SELECT * FROM execution_logs WHERE id = ?", (log_id,)).fetchone()
    conn.close()
    if not row:
        return JSONResponse({"error": "Log not found"}, status_code=404)
    return dict(row)

@app.get("/workflows", response_class=HTMLResponse)
async def workflows_page(request: Request):
    from core.workflow_manager import WorkflowManager
    from core.config_manager import load_settings
    workflows = WorkflowManager().list_workflows()
    settings = load_settings()
    return templates.TemplateResponse(
        request=request,
        name="workflows.html",
        context={
            "request": request,
            "workflows": workflows,
            "settings": settings
        }
    )

@app.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    from core.config_manager import load_settings
    from core.llm_client import model_name
    settings = load_settings()
    settings["vision_model_name"] = model_name()
    from core import keywords
    settings["keywords"] = keywords.load()
    return templates.TemplateResponse(
        request=request,
        name="settings.html",
        context={
            "request": request,
            "settings": settings
        }
    )

@app.get("/api/settings", response_class=JSONResponse)
async def api_get_settings():
    from core.config_manager import load_settings
    return load_settings()

@app.post("/api/settings", response_class=JSONResponse)
async def api_update_settings(payload: dict, request: Request):
    from core.config_manager import save_settings, VOICE_INPUT_MODES
    if "voice_device" in payload:
        return JSONResponse({"error": "Choose the input device in the desktop app."}, status_code=400)
    if {"keywords", "answer_voice", "voice_input","preferred_name"}.intersection(payload):
        require_local_action(request)
    try:
        if "preferred_name" in payload:
            from core.config_manager import preferred_name
            payload["preferred_name"] = preferred_name(payload["preferred_name"])
        if "voice_input" in payload and payload["voice_input"] not in VOICE_INPUT_MODES:
            raise ValueError("Select a voice recognition mode from the list.")
        if "keywords" in payload or "answer_voice" in payload:
            if payload.get("answer_voice","windows") not in ("windows","supertonic","off"):
                raise ValueError("Select a voice from the list.")
            if "keywords" in payload:
                from core import keywords
                keywords.save(payload.pop("keywords"))
        updated = save_settings(payload)
        if "voice_input" in payload:
            from core.event_bus import event_bus, EVENT_VOICE_INPUT
            event_bus.emit(EVENT_VOICE_INPUT, updated["voice_input"])
        return {"ok": True, "settings": updated}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)

@app.post("/api/settings/recalibrate-voice", response_class=JSONResponse)
def api_recalibrate_voice(request: Request):
    from concurrent.futures import Future, TimeoutError
    from core.event_bus import event_bus, EVENT_VOICE_RECALIBRATE
    require_local_action(request)
    # Only the desktop UI thread can start a microphone session. Cancel an
    # unhandled request so a delayed UI cannot turn the mic on unexpectedly.
    result = Future()
    event_bus.emit(EVENT_VOICE_RECALIBRATE, result)
    try:
        error = result.result(timeout=3)
    except TimeoutError:
        result.cancel()
        return JSONResponse({"error": "Open the Shadow desktop app and try again."}, status_code=503)
    if error:
        return JSONResponse({"error": error}, status_code=409)
    return {"ok": True}


@app.post("/api/settings/test-antigravity", response_class=JSONResponse)
def api_test_antigravity(request: Request):
    require_local_action(request)
    from core.llm_client import LLMClient
    try:
        LLMClient().check_connection()
        return {"ok": True, "message": "Antigravity responded successfully"}
    except RuntimeError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=502)


@app.get("/api/workflows")
async def api_workflows():
    from core.workflow_manager import WorkflowManager
    return WorkflowManager().list_workflows()

@app.get("/api/workflows/{workflow_id}")
async def api_get_workflow(workflow_id: int):
    from core.workflow_manager import WorkflowManager
    wf = WorkflowManager().get(workflow_id)
    if not wf:
        return JSONResponse({"error": "Workflow not found"}, status_code=404)
    return wf

@app.post("/api/workflows")
def api_create_workflow(payload: dict):
    from core.workflow_manager import WorkflowManager
    command = payload.get("command", "").strip()
    name = payload.get("name", "").strip() or None
    steps = payload.get("steps")
    if not command:
        return JSONResponse({"error": "Command string cannot be empty"}, status_code=400)
    try:
        wf_id, steps = WorkflowManager().save(command, steps=steps, name=name)
        return {"ok": True, "id": wf_id, "steps": steps}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)

@app.put("/api/workflows/{workflow_id}")
def api_update_workflow(workflow_id: int, payload: dict):
    from core.workflow_manager import WorkflowManager
    name = payload.get("name")
    command = payload.get("command")
    steps = payload.get("steps")
    try:
        updated = WorkflowManager().update(workflow_id, name=name, command=command, steps=steps)
        return {"ok": True, "workflow": updated}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)

@app.delete("/api/workflows/{workflow_id}")
async def api_delete_workflow(workflow_id: int):
    from core.workflow_manager import WorkflowManager
    try:
        WorkflowManager().delete(workflow_id)
        return {"ok": True, "id": workflow_id}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)

@app.post("/api/workflows/{workflow_id}/run")
async def api_run_workflow(workflow_id: int, request: Request):
    require_local_action(request)
    from core.workflow_manager import WorkflowManager
    from core.agent.service import get_service
    workflow = WorkflowManager().get(workflow_id)
    if not workflow:
        return JSONResponse({"error": "workflow not found"}, status_code=404)
    task = get_service().command_task(workflow['command'])
    return {"ok": True, "id": workflow_id, "name": workflow["name"], "task_id":task['id']}

@app.post("/api/spotlight/run")
async def api_spotlight_run(payload: dict, request: Request):
    """Executes a command dispatched from Desktop or Web Spotlight Command Palette."""
    require_local_action(request)
    command = str(payload.get("command", "")).strip()
    if not command:
        return JSONResponse({"error": "Command string cannot be empty"}, status_code=400)
    from core.agent.service import get_service
    try:
        task = get_service().command_task(command)
    except ValueError as exc:
        return JSONResponse({'error':str(exc)},status_code=400)
    return {"ok": True, "command": command, "task_id":task['id']}

@app.get("/api/spotlight/suggestions")
async def api_spotlight_suggestions():
    """Returns curated presets and suggestions for Spotlight command palette."""
    return [
        {
            "id": "whatsapp_msg",
            "category": "APPS",
            "title": "Open WhatsApp",
            "command": "open WhatsApp",
            "subtitle": "Try “Send hello to Alex on WhatsApp” for a message preview",
            "badge": "WhatsApp"
        },
        {
            "id": "screen_summary",
            "category": "VISION",
            "title": "Read & Summarize Screen Contents",
            "command": "read contents on the screen and summarize",
            "subtitle": "Read window video locally and summarize the text",
            "badge": "Vision AI"
        },
        {
            "id": "open_twitter",
            "category": "APPS",
            "title": "Open Twitter / X in Browser",
            "command": "Open Twitter",
            "subtitle": "Launches https://x.com or native desktop client",
            "badge": "Web / App"
        },
        {
            "id": "open_chatgpt",
            "category": "APPS",
            "title": "Open ChatGPT Web Assistant",
            "command": "Open ChatGPT",
            "subtitle": "Launches https://chatgpt.com in default browser",
            "badge": "Web / AI"
        },
        {
            "id": "email_hackathon_demo",
            "category": "EMAIL",
            "title": "Send Email via Outlook to Evaluator",
            "command": "Send an email using outlook to jp_vedaj@cb.amrita.edu about how good my hackathon demo was",
            "subtitle": "Recipient: jp_vedaj@cb.amrita.edu · Topic: Hackathon Demo Feedback",
            "badge": "Outlook COM"
        },
        {
            "id": "roi_dashboard",
            "category": "TELEMETRY",
            "title": "Launch Live ROI & Financial Engine",
            "command": "Open http://127.0.0.1:8000 in default browser",
            "subtitle": "Real-time Telemetry, PII Audit Logs & Cost Metrics",
            "badge": "Browser"
        },
        {
            "id": "notepad_notes",
            "category": "APPS",
            "title": "Draft Presentation Notes in Notepad",
            "command": "Launch Notepad and type hackathon notes for jury evaluation",
            "subtitle": "Process Spawning & Sandboxed Keystroke Injection",
            "badge": "Windows App"
        },
        {
            "id": "vision_click",
            "category": "VISION",
            "title": "Autonomous Vision Grounding Click",
            "command": "Click the Save Changes button",
            "subtitle": "Locate controls with Antigravity cloud vision",
            "badge": "Vision AI"
        },
        {
            "id": "taskmgr",
            "category": "SYSTEM",
            "title": "Inspect Desktop Performance & VRAM",
            "command": "Launch Task Manager",
            "subtitle": "Win32 Sandbox Process Monitor",
            "badge": "System"
        }
    ]

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
