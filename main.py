"""
Shadow Automator — Main Entrypoint (Phase 3 Complete Integration)
Integrates Spotlight UI (Member 3), Shadow cursor (Member 3), Toast Notifications (Member 3),
Orchestrator (Phase 3 Integration), OS Sandbox (Member 2), Vision Grounding (Member 1),
and Database/ROI Engine (Member 4).
"""

import sys
import os
import threading
import argparse
from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import QTimer

# Ensure workspace root in path
sys.path.append(os.path.abspath(os.path.dirname(__file__)))

from core.event_bus import event_bus
from core.orchestrator import orchestrator
from ui.spotlight import SpotlightUI, hotkey_listener
from ui.overlay import ShadowPointer
from ui.toast import ToastManager
from src.architecture.database_logger import init_db

def start_dashboard(sock):
    """Runs FastAPI Live ROI Dashboard server."""
    import uvicorn
    from src.architecture.roi_dashboard import app
    print(">> [Dashboard]", os.environ["AGENT_WORKSPACE_URL"])
    uvicorn.Server(uvicorn.Config(app, log_level="warning")).run(sockets=[sock])

def main():
    from dotenv import load_dotenv
    load_dotenv()
    parser = argparse.ArgumentParser(description="Shadow Automator - Autonomous Desktop Automation")
    parser.add_argument("--dashboard", action="store_true", help="Launch the Live ROI & Compliance Web Dashboard alongside desktop UI")
    parser.add_argument("--classic", action="store_true", help="Use the original command bar")
    parser.add_argument("--settings", action="store_true", help="Open native settings at startup")
    args = parser.parse_args()
    import socket
    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", int(os.getenv("ROI_DASHBOARD_PORT", "8000"))))
    except OSError:
        sock.bind(("127.0.0.1", 0))
    os.environ["AGENT_WORKSPACE_URL"] = f"http://127.0.0.1:{sock.getsockname()[1]}"

    print("==================================================================")
    print(">> Shadow Automator -- Antigravity Desktop Agent")
    print(">> Phase 3: System Pipeline Integration & Self-Healing ACTIVE")
    print("==================================================================")
    
    from core.agent.antigravity import standby
    threading.Thread(target=standby.warm, daemon=True).start()
    # Load desktop dependencies and open task history off the first command path.
    def warm_desktop():
        from core.agent.service import get_service
        get_service()
        from core.config_manager import get_setting
        if get_setting('answer_voice') == 'supertonic':
            from core.speaker import warm
            warm()
        import pyautogui
        import uiautomation
    threading.Thread(target=warm_desktop, daemon=True).start()

    # 1. Initialize SQLite schema
    init_db()

    # The dashboard provides task history and optional workspace controls.
    dashboard_thread = threading.Thread(target=start_dashboard, args=(sock,), daemon=True)
    dashboard_thread.start()

    # 3. Create Qt Application
    qt_app = QApplication(sys.argv)
    qt_app.setQuitOnLastWindowClosed(False)

    # 4. Initialize Toast Manager singleton
    ToastManager()

    from ui.native import EXE, NativeController
    from core.config_manager import get_setting
    from core.cohere_stt import warm
    if get_setting("voice_input") != "off":
        threading.Thread(target=warm, daemon=True).start()
    if not args.classic and EXE.exists():
        spotlight = NativeController()
        if args.settings:
            spotlight._send(view="settings")
    else:
        spotlight = SpotlightUI()
        spotlight.show_spotlight()
    qt_app.aboutToQuit.connect(spotlight.listener.stop)

    # 6. Display a non-activating pointer only during automation.
    pointer = ShadowPointer()

    # 6.5 Pump Tkinter events using PyQt5 timer (single root update drives all toplevels)
    def pump_tk():
        try:
            spotlight.update()
        except Exception:
            pass
        
    tk_timer = QTimer()
    tk_timer.timeout.connect(pump_tk)
    tk_timer.start(8)

    # 7. Start Global Hotkey Listener (Ctrl + Space)
    hotkey_thread = threading.Thread(target=hotkey_listener, args=(spotlight,), daemon=True)
    hotkey_thread.start()

    print(">> [Hotkeys] Press [Ctrl + Space] anywhere on desktop to toggle Spotlight.")
    print(">> [Hotkeys] Press [Ctrl + Alt + S] anywhere on desktop to toggle microphone.")
    print(">> [Hotkeys] Press [Esc] to dismiss Spotlight.")
    print(">> [Ready] Ready for AI-guided commands.")
    print("==================================================================")

    # Run PyQt5 Event Loop
    sys.exit(qt_app.exec_())

if __name__ == "__main__":
    main()
