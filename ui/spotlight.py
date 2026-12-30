"""Compact Shadow command island and native task feedback."""

import sys
import math
import os
import queue
import webbrowser
import threading
import time
import customtkinter as ctk
import tkinter as tk
from tkinter import font as tkfont
import keyboard

# Ensure workspace root in path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from ui.task_popup import VoiceSubtitle, TaskPopup, manual_question
from ui.voice import VoiceControls
from core.voice import SPEECH_ACTIVITY

try:
    from core.event_bus import (
        event_bus,
        EVENT_TASK_START,
        EVENT_PROGRESS,
        EVENT_TASK_SUCCESS,
        EVENT_TASK_FAILED,
        EVENT_TASK_STATUS,
        EVENT_VISUAL_THOUGHT,
        EVENT_VOICE_RECALIBRATE,
        EVENT_VOICE_INPUT,
    )
    HAS_EVENT_BUS = True
except ImportError:
    HAS_EVENT_BUS = False


try:
    from core.config_manager import get_setting
except ImportError:
    def get_setting(key, default=None):
        return default


def _enable_dwm_rounded_corners(window):
    """Applies native hardware DWM anti-aliased rounded corners and framing on Windows."""
    if sys.platform.startswith("win"):
        try:
            if getattr(window, "_dwm_corners_done", False):
                return
            import ctypes
            hwnd = ctypes.windll.user32.GetAncestor(window.winfo_id(), 2)
            if hwnd:
                # DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2
                pref = ctypes.c_int(2)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, 33, ctypes.byref(pref), 4
                )
                margins = (ctypes.c_int * 4)(1, 1, 1, 1)
                ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))
                window._dwm_corners_done = True
        except Exception:
            pass


# ─── Multi-Theme Palettes ──────────────────────────────────────────
from ui.theme import THEMES, motion_enabled

TRANSPARENT_KEY = "#000001"  # Chroma key fallback
BORDER_WIDTH    = 1          # Sleek modern brutalist 2px border

# Default tokens fallback
BG_CANVAS       = THEMES["neo_brutalist"]["bg_canvas"]
BG_CARD         = THEMES["neo_brutalist"]["bg_card"]
BG_ENTRY        = THEMES["neo_brutalist"]["bg_entry"]
BG_ROW          = THEMES["neo_brutalist"]["bg_row"]
BG_ROW_HOVER    = THEMES["neo_brutalist"]["bg_row_hover"]
BG_ROW_ACTIVE   = THEMES["neo_brutalist"]["bg_row_active"]
BORDER_BLACK    = THEMES["neo_brutalist"]["border_color"]
YELLOW_ACCENT   = THEMES["neo_brutalist"]["accent"]
CORAL_ACCENT    = THEMES["neo_brutalist"]["coral"]
MINT_ACCENT     = THEMES["neo_brutalist"]["mint"]
SKY_ACCENT      = THEMES["neo_brutalist"]["sky"]
LAVENDER_ACCENT = THEMES["neo_brutalist"]["lavender"]
TEXT_MAIN       = THEMES["neo_brutalist"]["text_main"]
TEXT_MUTED      = THEMES["neo_brutalist"]["text_muted"]
TEXT_DIM        = THEMES["neo_brutalist"]["text_dim"]


# ─── Curated Actions & Automation Presets ─────────────────────────
DEFAULT_ACTIONS = [
    {
        "id": "whatsapp_msg",
        "category": "APPS",
        "icon": "💬",
        "title": "Open WhatsApp",
        "command": "open WhatsApp",
        "subtitle": "Explicit sends go directly to a verified saved chat",
        "badge": "WhatsApp",
        "badge_color": MINT_ACCENT,
        "keywords": ["whatsapp", "chat", "message", "send", "hi", "social"],
    },
    {
        "id": "screen_summary",
        "category": "VISION",
        "icon": "👁",
        "title": "Read & Summarize Screen Contents",
        "command": "read contents on the screen and summarize",
        "subtitle": "Read window video locally and summarize the text",
        "badge": "Vision AI",
        "badge_color": YELLOW_ACCENT,
        "keywords": ["summarize", "read", "screen", "summary", "vision", "contents", "ocr"],
    },
    {
        "id": "open_twitter",
        "category": "APPS",
        "icon": "🐦",
        "title": "Open Twitter / X",
        "command": "Open Twitter",
        "subtitle": "Launches installed Twitter app or opens x.com",
        "badge": "Social App",
        "badge_color": SKY_ACCENT,
        "keywords": ["twitter", "x", "social", "tweet", "feed"],
    },
    {
        "id": "open_chatgpt",
        "category": "APPS",
        "icon": "🤖",
        "title": "Ask ChatGPT",
        "command": "Open ChatGPT",
        "subtitle": "Launches ChatGPT or opens chatgpt.com",
        "badge": "AI Engine",
        "badge_color": MINT_ACCENT,
        "keywords": ["chatgpt", "openai", "gpt", "ask", "ai", "search"],
    },
    {
        "id": "email_hackathon_demo",
        "category": "EMAIL",
        "icon": "📧",
        "title": "Open Outlook",
        "command": "Open Outlook",
        "subtitle": "Start a new email task with your own recipient",
        "badge": "Outlook COM",
        "badge_color": YELLOW_ACCENT,
        "keywords": ["email", "outlook", "jp_vedaj", "demo", "amrita", "send", "mail", "hackathon"],
    },
    {
        "id": "roi_dashboard",
        "category": "TELEMETRY",
        "icon": "📊",
        "title": "Launch Live ROI & Financial Engine",
        "command": "Open http://127.0.0.1:8000 in default browser",
        "subtitle": "Real-time Telemetry, PII Audit Logs & Cost Metrics",
        "badge": "Browser",
        "badge_color": MINT_ACCENT,
        "keywords": ["roi", "dashboard", "telemetry", "browser", "cost", "metrics", "financial"],
    },
    {
        "id": "notepad_notes",
        "category": "APPS",
        "icon": "📝",
        "title": "Draft Presentation Notes in Notepad",
        "command": "Launch Notepad and type hackathon notes for jury evaluation",
        "subtitle": "Process Spawning & Sandboxed Keystroke Injection",
        "badge": "Windows App",
        "badge_color": YELLOW_ACCENT,
        "keywords": ["notepad", "notes", "type", "presentation", "jury", "app"],
    },
    {
        "id": "vision_click",
        "category": "VISION",
        "icon": "🖱",
        "title": "Autonomous Vision Grounding Click",
        "command": "Click the Save Changes button",
        "subtitle": "Locate controls with Antigravity cloud vision",
        "badge": "Vision AI",
        "badge_color": CORAL_ACCENT,
        "keywords": ["click", "vision", "grounding", "button", "save", "antigravity"],
    },
    {
        "id": "system_taskmgr",
        "category": "SYSTEM",
        "icon": "⚡",
        "title": "Inspect Desktop Performance & VRAM",
        "command": "Launch Task Manager",
        "subtitle": "Win32 Sandbox Process Monitor",
        "badge": "System",
        "badge_color": LAVENDER_ACCENT,
        "keywords": ["task", "manager", "system", "vram", "performance", "sandbox"],
    },
]

SUGGESTION_CHIPS = [
    ("💬 Open WhatsApp", "open WhatsApp"),
    ("👁 Summarize Screen", "read contents on the screen and summarize"),
    ("📧 Outlook Evaluator", "Send an email using outlook to jp_vedaj@cb.amrita.edu about how good my hackathon demo was"),
    ("🐦 Twitter / X", "Open Twitter"),
    ("📊 Live ROI", "Open http://127.0.0.1:8000 in default browser"),
]

CATEGORY_TABS = [
    ("ALL", "All Presets"),
    ("APPS", "💬 Apps"),
    ("VISION", "👁 Vision"),
    ("EMAIL", "📧 Email"),
    ("TELEMETRY", "📊 ROI"),
    ("SYSTEM", "⚙ System"),
]


class SpotlightUI(VoiceControls, ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("Shadow")
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(fg_color=TRANSPARENT_KEY)
        if sys.platform == "win32":
            self.attributes("-transparentcolor", TRANSPARENT_KEY)
        self._W = min(492, self.winfo_screenwidth() - 34)
        self._pos_y = 18
        self._width, self._height = self._W, 58
        self.attributes("-alpha", .78)
        self._motion_id = 0
        self._notice = None
        self._focus_pending = False
        self._motion = motion_enabled()
        self._task_popup = None
        self._agent_task_id = None
        self.is_in_hud_mode = False
        self._expanded = False
        self._drawer = False
        self._progress = 0
        self._step = ""
        self._row_scale = 1
        self._ink = "#0A0A0D"
        self._accent = "#94E2FF"
        self.active_category = "ALL"
        self.active_theme_key = ""
        self.card = tk.Canvas(self, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        self.card.pack(fill="both", expand=True)
        self.card.bind("<Button-1>", self._click)
        self.card.bind("<Enter>", lambda _: self._expand(True))
        self.card.bind("<Leave>", lambda _: self._expand(False))
        self.card.bind("<Motion>", self._point)
        self.search_var = tk.StringVar()
        self.search_entry = tk.Entry(self.card, textvariable=self.search_var,
            relief="flat", bd=0, highlightthickness=0, bg=self._ink, fg="#FAFAFB",
            insertbackground=self._accent, selectbackground="#183340",
            selectforeground="#FFFFFF", font=("Segoe UI",-17))
        self.suggestions_frame = tk.Frame(self.card, bd=0)
        self.filter_bar = tk.Frame(self.card, bg=self._ink)
        self._filter_buttons = {}
        for key, label in CATEGORY_TABS:
            button = tk.Button(self.filter_bar, text="All" if key=="ALL" else label.split()[-1],
                relief="flat", bd=0, highlightthickness=0, padx=9, pady=3, cursor="hand2",
                font=("Segoe UI",-12,"bold"), command=lambda k=key:self._set_category(k))
            button.pack(side="left", padx=1)
            self._filter_buttons[key] = button
        tk.Button(self.filter_bar, text="History ↗", bg=self._ink, fg="#DBDCE2",
                  activebackground=self._ink, activeforeground=self._accent,
                  font=("Segoe UI",-12), bd=0, cursor="hand2", command=self._open_tasks).pack(side="right")
        self.placeholder = tk.Label(self.card, text="Ask Shadow to do something…", bg=self._ink,
                                    fg="#ACADB8", font=("Segoe UI",-16), cursor="xterm")
        self.placeholder.bind("<Button-1>",lambda _: self.search_entry.focus_set())

        # ── State Machine ─────────────────────────────────────────
        self._selected_by_key = False
        self.is_visible = False
        self.is_processing = False
        self.selected_index = 0
        self._row_widgets = []
        self._row_pool = []

        self._title_font = tkfont.Font(self, family="Segoe UI", size=-round(14*self._row_scale), weight="bold")
        self._detail_font = tkfont.Font(self, family="Segoe UI", size=-round(12*self._row_scale))
        self._toggle_pending = False
        self._start_time = time.monotonic()
        self._timer_job = None

        # Event queue
        self._ui_events = queue.Queue()
        self._init_voice()

        # Keyboard bindings
        self.search_entry.bind("<KeyRelease>", self._on_key_release)
        self.search_entry.bind("<Down>", self._on_key_down)
        self.search_entry.bind("<Up>", self._on_key_up)
        self.search_entry.bind("<Tab>", self._on_key_tab)
        self.search_entry.bind("<Return>", self._on_key_return)
        self.bind("<Escape>", lambda e: self._cancel_running_task() if self._task_popup else self.hide_spotlight())

        # Bind event bus
        if HAS_EVENT_BUS:
            event_bus.subscribe(EVENT_PROGRESS, self._on_progress)
            event_bus.subscribe(EVENT_TASK_SUCCESS, self._on_success)
            event_bus.subscribe(EVENT_TASK_FAILED, self._on_failure)
            event_bus.subscribe(EVENT_TASK_STATUS, self._on_task_status)
            event_bus.subscribe(EVENT_VISUAL_THOUGHT, self._on_visual_thought)
            event_bus.subscribe(EVENT_VOICE_RECALIBRATE,
                                lambda result: self._ui_events.put(("voice_recalibrate", result)))
            event_bus.subscribe(EVENT_VOICE_INPUT,
                                lambda mode: self._ui_events.put(("voice_input", mode)))

        self._poll_toggle()
        self._reload_theme_from_settings()
        self.withdraw()

    # ── Theme Management ──────────────────────────────────────────
    def apply_theme(self, theme_key):
        self.active_theme_key = theme_key if theme_key in THEMES else "neo_brutalist"
        self.current_theme = THEMES[self.active_theme_key]
        self.suggestions_frame.configure(bg=self.current_theme["bg_card"])
        self._set_category(self.active_category)
        for i in range(len(self._row_widgets)):
            self._draw_row(i)

    def _set_category(self, category_key):
        self.active_category = category_key
        for key, button in self._filter_buttons.items():
            button.configure(bg="#393838" if key==category_key else self._ink,
                             fg=self._accent if key==category_key else "#CBD0DA",
                             activebackground="#34353A", activeforeground="#FFFFFF")
        self._update_suggestions()

    def _point(self, event):
        self.card.configure(cursor="hand2" if self.is_in_hud_mode or event.x > self._W-127 or event.x < 52 else "xterm")

    def _click(self, event):
        if self._voice_compact:
            self.show_spotlight()
            return
        if self.is_in_hud_mode:
            if self._width > 225 and event.x < 52:
                self._toggle_voice()
            elif self._expanded and event.x > self._width-43 and self._width > 250:
                self._cancel_running_task()
            else:
                self._expand(True)
        elif self._W-127 <= event.x < self._W-87 and event.y < 58:
            self._toggle_voice()
        elif event.x >= self._W-52 and event.y < 58:
            if self.search_var.get().strip():
                self.on_execute()
            else:
                self._toggle_drawer()
        elif event.x < 52 or event.x >= self._W-87:
            self._toggle_drawer()
        else:
            self.search_entry.focus_set()

    def _toggle_drawer(self):
        self._drawer = not self._drawer
        self._resize_for_content(len(self._row_widgets))
        self.search_entry.focus_set()

    def _on_key_release(self, event):
        if event.keysym not in ("Up","Down","Tab","Return","Escape"):
            self._update_suggestions()
            self._paint()

    def _open_tasks(self):
        from core.agent.workspace import task_url
        webbrowser.open(task_url("").split("?")[0])

    def _reload_theme_from_settings(self):
        try:
            from core.config_manager import get_setting
            theme_key = get_setting("spotlight_theme", "neo_brutalist")
            if theme_key != self.active_theme_key:
                self.apply_theme(theme_key)
        except Exception:
            pass

    def _update_suggestions(self):
        query = self.search_var.get().strip().lower()
        cat = self.active_category

        filtered = []
        for item in DEFAULT_ACTIONS:
            if cat != "ALL" and item["category"] != cat:
                continue
            if query:
                text_match = (
                    query in item["title"].lower()
                    or query in item["command"].lower()
                    or query in item["subtitle"].lower()
                    or any(query in kw for kw in item.get("keywords", []))
                )
                if not text_match:
                    continue
            filtered.append(item)

        raw = self.search_var.get().strip()
        if query and not filtered:
            filtered = [{
                "id": "custom_run", "category": "CUSTOM", "icon": "✦",
                "title": raw, "command": raw,
                "subtitle": "Antigravity will plan the steps and check the active window",
                "badge": "Desktop agent",
            }]

        t = self.current_theme
        max_rows = max(1, min(5, (self.winfo_screenheight() - self._pos_y - 200) // 54))
        visible = filtered[:max_rows]
        self._selected_by_key = False
        for row in self._row_widgets[len(visible):]:
            row["row"].pack_forget()
        for idx, item in enumerate(visible):
            if idx == len(self._row_pool):
                canvas = tk.Canvas(self.suggestions_frame, height=round(54*self._row_scale), relief="flat", cursor="hand2",
                                   highlightthickness=0, bd=0, bg=t["bg_card"])
                canvas.bind("<Button-1>", lambda e, i=idx: self._execute_command_text(self._row_widgets[i]["item"]["command"]))
                canvas.bind("<Enter>", lambda e, i=idx: self._select_row(i))
                canvas.bind("<Configure>", lambda e, i=idx: self._draw_row(i))
                self._row_pool.append({"row":canvas, "item":None})
            row = self._row_pool[idx]
            if not row["row"].winfo_manager():
                row["row"].pack(fill="x", pady=1)
            if row["item"] != item:
                row["item"] = item
                self._draw_row(idx)
        self._row_widgets = self._row_pool[:len(visible)]
        self._select_row(0)
        self._resize_for_content(len(self._row_widgets))

    @staticmethod
    def _fit(text, font, width):
        text = " ".join(text.split())[:400]
        if font.measure(text) <= width:
            return text
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if font.measure(text[:mid] + "…") <= width:
                lo = mid
            else:
                hi = mid - 1
        return text[:lo] + "…"

    def _draw_row(self, index):
        if index >= len(self._row_pool):
            return
        row = self._row_pool[index]
        canvas, item = row["row"], row["item"]
        t = self.current_theme
        active = index == self.selected_index
        scale = self._row_scale
        w = canvas.winfo_width() / scale
        if not item or w < 20:
            return
        canvas.delete("all")
        color = t["bg_row_active"] if active else t["bg_row"]
        canvas.create_rectangle(0,0,w,54,fill=t["bg_card"],outline="")
        canvas.create_polygon(12,0,w-12,0,w,0,w,12,w,42,w,54,w-12,54,12,54,0,54,0,42,0,12,0,0,
                              smooth=True, fill=color, outline="")
        if active:
            canvas.create_line(3,16,3,38,width=3,fill=t["accent"],capstyle="round")
        canvas.create_text(27,27,text=item["icon"],font=("Segoe UI Emoji",-round(18*scale)),fill=t["text_main"])
        badge = item.get("badge", "Action")
        available = max(30,(w-116)*scale-self._detail_font.measure(badge))
        for key, y, font, ink in (("title",17,self._title_font,"text_main"),
                                   ("subtitle",37,self._detail_font,"text_muted")):
            canvas.create_text(50,y,text=self._fit(item[key],font,available),anchor="w",font=font,fill=t[ink])
        canvas.create_text(w-46,27,anchor="e",text=badge,font=self._detail_font,
                           fill=t["mint"] if badge=="Review first" else t["text_muted"])
        if active:
            canvas.create_text(w-22,27,text="↵",font=("Segoe UI",-round(17*scale),"bold"),fill=t["text_main"])
        canvas.scale("all", 0, 0, scale, scale)

    def _select_row(self, index):
        if not self._row_widgets:
            return
        previous = self.selected_index
        self.selected_index = max(0, min(index, len(self._row_widgets) - 1))
        if previous != self.selected_index:
            self._draw_row(previous)
            self._draw_row(self.selected_index)

    def _resize_for_content(self, count):
        if not self.is_in_hud_mode and self.is_visible:
            self._morph(self._W, 110 + count*56 if self._drawer else 58)

    def _morph(self, width, height, closing=False):
        self._motion_id += 1
        token = self._motion_id
        w0,h0 = self._width,self._height
        started = time.perf_counter()
        def frame():
            if token != self._motion_id:
                return
            elapsed = time.perf_counter() - started
            t = min(1, elapsed / .19) if self._motion and (w0,h0)!=(width,height) else 1
            eased = 1 - (1-t)**4
            w = self._width = round(w0+(width-w0)*eased)
            h = self._height = round(h0+(height-h0)*eased)
            x = (self.winfo_screenwidth()-w)//2
            tk.Wm.wm_geometry(self, f"{w}x{h}+{x}+{self._pos_y}")
            self._paint()
            if t < 1:
                self.after(12, frame)
            elif closing:
                self.withdraw()
            elif self._focus_pending and not self.is_in_hud_mode:
                self._focus_pending = False
                self.search_entry.focus_set()
        frame()

    def _paint(self):
        c = self.card
        c.delete("all")
        w,h = self._width,self._height
        radius = min(28,h//2-1,w//2-1)
        corners = ((w-1-radius,radius+1,-90), (w-1-radius,h-1-radius,0),
                   (radius+1,h-1-radius,90), (radius+1,radius+1,180))
        outline = [(cx+radius*math.cos(math.radians(angle)), cy+radius*math.sin(math.radians(angle)))
                   for cx,cy,start in corners for angle in range(start,start+91,6)]
        c.create_polygon(outline,fill=self._ink,outline="#555969")
        busy = self.is_in_hud_mode
        if busy or w < self._W-3 or not self.is_visible:
            self.search_entry.place_forget()
            self.placeholder.place_forget()
            self.filter_bar.place_forget()
            self.suggestions_frame.place_forget()
        else:
            self.search_entry.place(x=54,y=12,width=w-182,height=34)
            self.placeholder.configure(text=self._voice_label() or "Ask Shadow to do something…")
            if self.search_var.get():
                self.placeholder.place_forget()
            else:
                self.placeholder.place(x=57,y=13,height=32)
                self.placeholder.lift()
            x = w-107
            ink = "#67EAC4" if self.listener.ready else (self._accent if self.listener.active else "#C1C7D5")
            if self.listener.active:
                c.create_oval(x-17,12,x+17,46,fill="#173F3A",outline="")
            c.create_oval(x-4,17,x+4,31,fill=ink,outline="")
            c.create_arc(x-8,19,x+8,35,start=180,extent=180,style="arc",outline=ink,width=2)
            c.create_line(x,35,x,39,fill=ink,width=2)
            c.create_line(x-4,39,x+4,39,fill=ink,width=2)
            offset = 3 if self._drawer else -3
            c.create_line(w-76,29+offset,w-70,29-offset,w-64,29+offset,
                          fill="#BFC0CA",width=2,capstyle="round",joinstyle="round")
            c.create_oval(w-48,11,w-12,47,fill=self._accent,outline="")
            c.create_text(w-30,28,text="↑" if self.search_var.get().strip() else "+",
                          font=("Segoe UI",-21,"bold"),fill=self._ink)
            if self._drawer and h > 103:
                self.filter_bar.place(x=15,y=58,width=w-30,height=30)
                self.suggestions_frame.place(x=16,y=95,width=w-32,height=h-110 if h>110 else 1)
            else:
                self.filter_bar.place_forget()
                self.suggestions_frame.place_forget()
        center = min(w//2,30)
        y = h//2 if busy or w < self._W-3 else 29
        self._bars = [c.create_line(center+i*5,y-a,center+i*5,y+a,width=3,
                                    capstyle="round",fill="#67EAC4" if self.listener.ready else self._accent)
                      for i,a in zip(range(-2,3),(3,7,10,6,3))]
        if busy and self._notice and w > 225:
            c.create_text(52,y,anchor="w",text=self._fit(self._step,self._title_font,w-69),
                          font=self._title_font,fill="#F3F4F7")
        elif busy and w > 225:
            c.create_text(57,y-8,anchor="w",text=self._fit(self._step,self._title_font,w-146),
                          font=self._title_font,fill="#F3F4F7")
            c.create_text(57,y+10,anchor="w",text=self._voice_label() or ("Shadow   ·   Working" if self.is_processing else "Shadow   ·   Waiting"),
                          font=self._detail_font,fill="#B8BCC7")
            c.create_text(w-23,y,text="×",font=("Segoe UI",-22),fill="#EDEEF2")
            c.create_text(w-48,y,anchor="e",tags="time",text="",font=self._detail_font,fill=self._accent)
        if busy and self.is_processing and self._progress:
            c.create_line(20,h-5,20+max(1,w-40)*self._progress,h-5,
                          width=2,fill=self._accent,capstyle="round")

    def _expand(self, expanded):
        if self.is_in_hud_mode and self.is_processing and expanded != self._expanded:
            self._expanded = expanded
            self._morph(380 if expanded else 60, 56 if expanded else 42)

    def _tick_timer(self):
        if self._timer_job:
            self.after_cancel(self._timer_job)
            self._timer_job = None
        if not self.is_processing:
            return
        elapsed = time.monotonic()-self._start_time
        if self._motion:
            for i,bar in enumerate(self._bars):
                a = 2 + 7*(.5+.5*math.sin(elapsed*7-i*1.25))
                x,y = 20+i*5,self._height//2
                self.card.coords(bar,x,y-a,x,y+a)
        self.card.itemconfigure("time", text=f"{elapsed:.0f}s")
        self._timer_job = self.after(24 if self._motion else 500,self._tick_timer)

    def _show_execution_view(self, command):
        self.is_in_hud_mode = True
        self._drawer = self._expanded = False
        self._step = "Thinking…"
        self._progress = 0
        self.search_entry.configure(state="disabled")
        self._morph(60,42)
        self._tick_timer()

    def _cancel_running_task(self):
        if self._task_popup:
            self._respond_to_task(self._agent_task_id, "cancel", {})
        elif self.is_processing or self._paused:
            self._heard("stop")

    # ── Keyboard Navigation Handlers ───────────────────────────────
    def _on_key_down(self, event):
        if not self._row_widgets:
            return "break"
        new_idx = (self.selected_index + 1) % len(self._row_widgets)
        if not self._drawer:
            self._toggle_drawer()
        self._selected_by_key = True
        self._select_row(new_idx)
        return "break"

    def _on_key_up(self, event):
        if not self._row_widgets:
            return "break"
        new_idx = (self.selected_index - 1) % len(self._row_widgets)
        if not self._drawer:
            self._toggle_drawer()
        self._selected_by_key = True
        self._select_row(new_idx)
        return "break"

    def _on_key_tab(self, event):
        if 0 <= self.selected_index < len(self._row_widgets):
            chosen = self._row_widgets[self.selected_index]["item"]["command"]
            self.search_var.set(chosen)
            self.search_entry.icursor("end")
            self._paint()
            self._update_suggestions()
        return "break"

    def _on_key_return(self, event):
        self.on_execute()
        return "break"

    # ── Execution Pipeline Dispatch ────────────────────────────────
    def on_execute(self):
        typed = self.search_var.get().strip()
        if typed and not self._selected_by_key:
            command = typed
        elif 0 <= self.selected_index < len(self._row_widgets):
            command = self._row_widgets[self.selected_index]["item"]["command"]
        else:
            return
        self._execute_command_text(command, reply_to=self._follow_up(command))

    def _execute_command_text(self, command: str, *, voice=False, reply_to=None):
        if self.is_processing or self._paused or self._task_popup or not command:
            return

        self._dismiss_answer()
        self.is_processing = True
        self._agent_task_id = None
        self._notice = None
        self._requested_command = command
        self._start_time = time.monotonic()
        self._show_execution_view(command)

        if HAS_EVENT_BUS:
            threading.Thread(
                target=lambda: event_bus.emit(EVENT_TASK_START, {"command": command, "origin": getattr(self, "_origin", None), "voice":voice, "reply_to":reply_to}),
                daemon=True,
            ).start()
        else:
            self._on_failure({"error": "Agent event service is unavailable. No task was executed."})

    def _on_progress(self, data):
        if (data or {}).get('task_id'):
            if not getattr(self,'_agent_task_id',None) and data.get('objective')==getattr(self,'_requested_command',None):
                self._agent_task_id = data['task_id']
                self._ui_events.put(("voice_bound",None))
            if data['task_id']!=getattr(self,'_agent_task_id',None):
                if data.get('desktop') and not self.is_in_hud_mode and self.is_visible:
                    self._ui_events.put(("dismiss", None))
                return
            if data.get("objective") and getattr(self._task_popup,"contact",None) and self.is_processing:
                self._requested_command = data["objective"]
        step_text = (data or {}).get("step", "")
        self._ui_events.put(("step", (step_text, (data or {}).get("progress",0))))
        if (data or {}).get("preview"):
            self._ui_events.put(("preview", data["task_id"]))

    def _on_success(self, data):
        data = data or {}
        if data.get('task_id') and data['task_id']!=getattr(self,'_agent_task_id',None): return
        self._ui_events.put(("success", data))

    def _on_failure(self, data):
        if (data or {}).get('task_id') and data['task_id']!=getattr(self,'_agent_task_id',None): return
        self._ui_events.put(("failure", (data or {}).get("error", "Unknown error")))

    def _on_task_status(self, data):
        if (data or {}).get('task_id') != getattr(self, '_agent_task_id', None):
            return
        self._ui_events.put(('task_status', data))

    def _on_visual_thought(self, data):
        self._ui_events.put(("visual_thought", data))

    def _drain_ui_events(self):
        while True:
            try:
                kind, data = self._ui_events.get_nowait()
            except queue.Empty:
                return

            if kind.startswith("voice_") or kind=="speech":
                self._voice_event(kind,data)
            elif self._voice_interrupt and kind in ("success","failure","task_status"):
                if kind == "failure" and not self._agent_task_id:
                    self._voice_interrupt = None
                    self._handle_pipeline_failure(data)
                continue
            elif kind == "dismiss":
                self.hide_spotlight()
            elif kind == "step":
                self._step,self._progress = data
                self._paint()
            elif kind == "preview" and data == self._agent_task_id:
                self._expanded = True
                self._morph(min(620, max(380, self._title_font.measure(self._step)+154)), 56)
            elif kind == "visual_thought":
                self._step = (data or {}).get("thought", self._step)
                self._paint()
            elif kind == "success":
                self._handle_pipeline_success(data)
            elif kind == "failure":
                self._handle_pipeline_failure(data)
            elif kind == "response":
                self._finish_response(*data)
            elif kind == "task_status":
                self._handle_task_status(data)

    def _close_task_popup(self):
        if self._task_popup:
            self.listener.reply_window = None
            self._task_popup.destroy()
            self._task_popup = None
            if self._voice_suspended:
                self._voice_suspended = False
                self.listener.start()

    def _handle_task_status(self, data):
        if data['task_id'] != self._agent_task_id:
            return
        signature = (data["task_id"],data["status"],data.get("hint"),data.get("question"),(data.get("pending") or {}).get("key"),
                     data.get("contact_prompt"))
        if self._task_popup and getattr(self._task_popup,"signature",None)==signature:
            return
        self._close_task_popup()
        self.is_processing = False
        if self._timer_job:
            self.after_cancel(self._timer_job)
            self._timer_job = None
        status = data['status']
        if status == 'cancelled':
            self._restore_search_view()
            return
        hint = data.get("hint", "")
        if data.get("answer_error") and hint and status=="needs_input":
            self._present_answer(hint)
            return
        if (status != "awaiting_approval" and not data.get("question") and not data.get("contact_prompt")
                and not (status == "needs_input" and
                         ("?" in hint or hint.startswith(("Several chats", "Sign in directly", "No matching chat"))))):
            self._show_notice(hint or data.get("summary") or "Task stopped", 4300)
            return
        self._step = "Waiting for your response"
        self._paint()
        if status == "needs_input" and not manual_question(data):
            self._task_popup = VoiceSubtitle(self, data)
            self.listener.reply_window = object()
        else:
            if manual_question(data) and self.listener.active:
                self._voice_suspended = self._listening_before_recalibration is not False
                self._listening_before_recalibration = None
                self.listener.stop()
                if self._setup_panel:
                    self._voice_setup("")
            self._task_popup = TaskPopup(self, data, self._respond_to_task)
        self._task_popup.signature = signature

    def _respond_to_task(self, task_id, command, payload):
        if task_id != self._agent_task_id or not self._task_popup or self.is_processing:
            return
        popup = self._task_popup
        self.listener.reply_window = None
        popup.withdraw()
        self.is_processing = True
        self._step = "Stopping…" if command == "cancel" else "Continuing…"
        self._paint()
        self._tick_timer()

        def respond():
            from core.agent.service import get_service
            error = None
            try:
                service = get_service()
                service.command(task_id, command, payload)
            except Exception:
                error = "This response could not be applied. Check the current task."
            self._ui_events.put(('response', (popup, command, error)))
        threading.Thread(target=respond, daemon=True).start()

    def _finish_response(self, popup, command, error):
        if self._task_popup is not popup:
            return
        if error:
            self.is_processing = False
            if getattr(popup,"voice_reply",False):
                self.listener.reply_window = object()
            popup.deiconify()
            popup.note.configure(text=error, text_color=self.current_theme['coral'])
            return
        self._close_task_popup()

    def _show_notice(self, text, duration):
        self._close_task_popup()
        self.is_processing = False
        self.is_in_hud_mode = True
        self._notice = token = object()
        self._step = text
        self._morph(min(620, max(380, self._title_font.measure(text)+76)), 48)
        def finish():
            if self._notice is token:
                self._restore_search_view()
        self.after(duration, finish)

    def _dismiss_answer(self):
        from core import speaker
        speaker.stop()
        popup = getattr(self, "_answer_popup", None)
        if popup:
            self.listener.reply_window = None
            self._answer_popup = None
            self._answer_text = ""
            self._answer_id = None
            self._speech_overlap = None
            popup.close()
            self._paint()

    def _pause_answer(self, pause):
        if self._playback.finished.is_set():
            if not pause:
                self._replay_answer()
            return
        if pause:
            self._playback.paused.set()
        else:
            self._playback.paused.clear()
        self._paint()

    def _replay_answer(self, delta=0):
        from core import speaker
        self._answer_rate = max(.8,min(1.2,self._answer_rate + delta))
        self._playback = speaker.say(self._answer_text, rate=self._answer_rate)
        self._answer_deadline = time.monotonic()+16

    def _present_answer(self, text, task_id=None):
        from core import speaker
        from core.config_manager import addressed
        text = addressed(text)
        from ui.answer import AnswerPanel
        self._dismiss_answer()
        self._restore_search_view()
        self._answer_id = task_id
        self._answer_text, self._answer_rate = text, 1.0
        popup = self._answer_popup = AnswerPanel(text, self._dismiss_answer, motion=self._motion)
        popup.show()
        self.listener.reply_window = object()
        self._playback = speaker.say(text)
        self._answer_deadline = time.monotonic()+max(16,len(text)*.065)
        self._paint()
        def expire():
            if self._answer_popup is not popup:
                return
            now = time.monotonic()
            if not self._playback.finished.is_set() or self.listener.status in SPEECH_ACTIVITY:
                self._answer_deadline = max(self._answer_deadline, now+16)
            if now >= self._answer_deadline:
                self._dismiss_answer()
            else:
                self.after(500, expire)
        expire()

    def _handle_pipeline_success(self, data):
        self.is_processing = False
        self._close_task_popup()
        if data.get("spoken"):
            self._present_answer(data["summary"],data.get("task_id"))
        else:
            self._show_notice(data.get("summary") or "Done", 1500)
            if data.get("explorer_handle") and self.listener.active:
                token = object()
                self._folder_reply = self.listener.reply_window = token
                self._folder_handle = data["explorer_handle"]
                def expire():
                    if self.listener.reply_window is token:
                        self.listener.reply_window = None
                self.after(15000, expire)

    def _handle_pipeline_failure(self, error_msg):
        self._show_notice(str(error_msg), 4300)

    def _restore_search_view(self):
        import ctypes
        if hasattr(ctypes, "windll"):
            user = ctypes.windll.user32
            handle = user.GetForegroundWindow()
            if handle and handle != user.GetAncestor(self.winfo_id(), 2):
                self._origin = handle
        self._notice = None
        self.is_in_hud_mode = self._expanded = False
        self._agent_task_id = self._requested_command = None
        self.search_entry.configure(state="normal")
        self.search_var.set("")
        self._update_suggestions()
        if self.is_visible:
            self._focus_pending = True
            self._morph(self._W,58)

    def request_toggle(self):
        # Tk is pumped by Qt, so after() from the keyboard thread can block.
        self._toggle_pending = True

    def _poll_toggle(self):
        try:
            if self._toggle_pending:
                self._toggle_pending = False
                self.toggle_spotlight()
            self._drain_ui_events()
        except Exception as exc:
            print(f">> [Hotkeys] Toggle note: {exc}")
        try:
            self.after(16, self._poll_toggle)
        except Exception:
            pass

    def toggle_spotlight(self):
        if self._task_popup:
            self._task_popup.lift()
            return
        if self.is_visible and not self._voice_compact:
            self.hide_spotlight()
        else:
            self.show_spotlight()

    # ── Open & Close Animations (60+ FPS Fluid Motion Engine) ──────
    def show_spotlight(self):
        self._voice_compact = False
        if self.is_visible:
            return
        import ctypes
        self._origin = ctypes.windll.user32.GetForegroundWindow() if hasattr(ctypes, "windll") else None
        self._reload_theme_from_settings()
        self._drawer = False
        self._update_suggestions()
        self.is_visible = True
        self._focus_pending = True
        self._width,self._height = 60,42
        self._morph(self._W,58)
        self.deiconify()
        self.lift()
        self.focus_force()
        self.search_entry.focus_set()

    def hide_spotlight(self):
        if getattr(self, "_answer_popup", None):
            self._dismiss_answer()
            return
        if self.is_in_hud_mode:
            self._expand(not self._expanded)
        elif self.is_visible and self.listener.active:
            self._voice_compact = True
            self._focus_pending = False
            self._morph(60,42)
        elif self.is_visible:
            self._voice_compact = False
            self.is_visible = False
            self._morph(60,42,closing=True)


def hotkey_listener(app):
    """Global Ctrl+Space and Ctrl+Alt+S listener."""
    if _listen_win32_hotkey(app):
        return
    keyboard.add_hotkey("ctrl+alt+s", lambda: app._ui_events.put(("voice_toggle",None)), suppress=False)
    keyboard.add_hotkey("ctrl+space", app.request_toggle, suppress=False)
    print(">> [Hotkeys] Ctrl+Space and Ctrl+Alt+S hooked via keyboard listener.")
    keyboard.wait()


def _listen_win32_hotkey(app):
    if not sys.platform.startswith("win"):
        return False
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    MOD_ALT = 0x0001
    MOD_CONTROL = 0x0002
    MOD_NOREPEAT = 0x4000
    VK_SPACE = 0x20
    VK_S = 0x53
    WM_HOTKEY = 0x0312
    HOTKEY_ID = 1

    if not user32.RegisterHotKey(None, HOTKEY_ID, MOD_CONTROL | MOD_NOREPEAT, VK_SPACE):
        err = ctypes.get_last_error()
        print(f">> [Hotkeys] RegisterHotKey failed (error {err}). Falling back to keyboard hook.")
        return False

    voice_key = user32.RegisterHotKey(None, 2, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_S)
    if not voice_key:
        err = ctypes.get_last_error()
        print(f">> [Hotkeys] Ctrl+Alt+S RegisterHotKey failed (error {err}).")
    else:
        print(">> [Hotkeys] Ctrl+Space and Ctrl+Alt+S registered.")

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    class MSG(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("message", wintypes.UINT),
            ("wParam", wintypes.WPARAM),
            ("lParam", wintypes.LPARAM),
            ("time", wintypes.DWORD),
            ("pt", POINT),
        ]

    msg = MSG()
    try:
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                app.request_toggle()
            elif msg.message == WM_HOTKEY and msg.wParam == 2:
                app._ui_events.put(("voice_toggle",None))
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
    finally:
        if voice_key:
            user32.UnregisterHotKey(None, 2)
        user32.UnregisterHotKey(None, HOTKEY_ID)
    return True


if __name__ == "__main__":
    app = SpotlightUI()
    t = threading.Thread(target=hotkey_listener, args=(app,), daemon=True)
    t.start()
    app.mainloop()
