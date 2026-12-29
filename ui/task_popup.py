"""Nonmodal Shadow questions. Secrets stay in the destination application."""
import re
import sys
import time

import customtkinter as ctk

from ui.theme import motion_enabled


def chime():
    if sys.platform == "win32":
        import winsound
        try:
            winsound.PlaySound("SystemNotification", winsound.SND_ALIAS | winsound.SND_ASYNC)
        except RuntimeError:
            winsound.MessageBeep()


def critical_question(data):
    pending = data["pending"]
    draft = pending.get("draft")
    if draft:
        return f"Send to {draft['recipient']}?\n{draft['body']}"
    action = pending["action"]
    args = action["args"]
    target = args.get("target", action.get("expect", ""))
    app = data.get("app") or "the active window"
    if args.get("op") == "key":
        return f"Press {target} in {app}? Check what's selected first."
    return f"Use “{target}” in {app}?"


def manual_question(data):
    question = data.get("question") or data.get("hint") or ""
    return bool(re.search(r"password|passcode|secret|verification code|sign in|one.time code|\bpin\b|\botp\b", question, re.I))


class RoundedPrompt(ctk.CTkToplevel):
    """Mask the window outside the rounded card, including on Windows 10."""
    def __init__(self, parent, opacity):
        super().__init__(parent)
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", opacity)
        background = "#151519"
        if sys.platform == "win32":
            background = "#000001"
            self.attributes("-transparentcolor", background)
        self.configure(fg_color=background)
        self.card = ctk.CTkFrame(self, fg_color="#151519", corner_radius=21,
                                 border_width=1, border_color="#416A84")
        self.card.pack(fill="both", expand=True)


class VoiceSubtitle(RoundedPrompt):
    """Non-editable voice prompt anchored beneath the command island."""
    def __init__(self, parent, data):
        super().__init__(parent, .90)
        self.contact = data.get("contact_prompt")
        self.question = data.get("question") or data.get("hint") or "What should I do?"
        self.voice_reply = True
        self.task_id = data["task_id"]
        self.suggestions = "   ·   ".join(f"{i}. {name}" for i,name in
                                         enumerate((self.contact or {}).get("choices", []),1))
        self.cancel_button = ctk.CTkButton(
            self.card, text="×", command=self.cancel, width=30, height=30,
            corner_radius=15, font=("Segoe UI", 20), fg_color="#24242C",
            text_color="#F6F6F9", hover_color="#183340")
        self.cancel_button.pack(side="right", padx=(0,12), pady=12)
        self.note = ctk.CTkLabel(self.card, text="", font=("Segoe UI",14),
                                 text_color="#F6F6F9", wraplength=350, justify="center")
        self.note.pack(padx=(16,10),pady=(10,2))
        self.note.bind("<Button-1>",lambda _:parent._toggle_voice())
        self.hint = ctk.CTkLabel(self.card, text="", font=("Segoe UI",12),
                                 text_color="#94E2FF", height=17)
        self.hint.pack(pady=(0,11))
        self.hint.bind("<Button-1>",lambda _:parent._toggle_voice())
        self.bind("<Escape>", lambda _: self.cancel())
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.refresh(parent.listener.ready)
        self.update_idletasks()
        scale = self._get_window_scaling()
        x = max(0, round((self.winfo_screenwidth()-425*scale)/2))
        self.geometry(f"425x{max(64,round(self.winfo_reqheight()/scale))}+{x}+88")
        self.deiconify()
        chime()

    def cancel(self):
        if self.master._task_popup is self:
            self.master._respond_to_task(self.task_id, "cancel", {})

    def refresh(self, listening):
        text = self.question
        if self.contact:
            text = "Say the name or number\n"+self.suggestions if self.suggestions else "Say the saved chat name"
        self.note.configure(text=text)
        mode = self.master.listener.mode
        if mode == "off":
            hint = "Voice input off · enable in Settings"
        elif listening:
            hint = "Listening · any voice can reply" if mode == "anyone" else "Listening · just say your reply"
        else:
            hint = "Tap to answer by voice"
        self.hint.configure(text=hint)


class TaskPopup(RoundedPrompt):
    """Small, translucent prompt. Only a deliberate button click commits a critical action."""
    def __init__(self, parent, data, respond):
        super().__init__(parent, .91)
        critical = data["status"] == "awaiting_approval"
        question = critical_question(data) if critical else data.get("question") or data.get("hint")
        manual = not critical and manual_question(data)
        if manual:
            question = "Sign in directly in the app. Choose Continue when you're done."
        width = min(460, parent.winfo_screenwidth()-32)
        self.note = ctk.CTkLabel(self.card, text=question, anchor="w", justify="left", wraplength=width-42,
                                 font=("Segoe UI", 15), text_color="#F6F6F9")
        self.note.pack(fill="x", padx=18, pady=(13, 7))
        self.buttons = {}
        row = ctk.CTkFrame(self.card, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(4,12))

        def submit():
            if critical:
                respond(data["task_id"], "approve", {"key":data["pending"]["key"]})
                return
            if manual:
                respond(data["task_id"], "resume", {"feedback":"I signed in directly in the app. Continue."})

        def cancel():
            respond(data["task_id"], "cancel", {})

        def button(label, callback, primary):
            widget = ctk.CTkButton(row, text=label, command=callback, width=94, height=32,
                                   corner_radius=16, font=("Segoe UI",13,"bold"),
                                   fg_color="#94E2FF" if primary else "#24242C",
                                   text_color="#151519" if primary else "#E8E9EF",
                                   hover_color="#BAEEFF" if primary else "#40414A")
            widget.pack(side="right", padx=(6,0))
            self.buttons[label] = widget

        button("Proceed" if critical else "Continue", submit, True)
        button("Cancel", cancel, False)
        self.bind("<Escape>",lambda _:cancel())
        self.protocol("WM_DELETE_WINDOW",cancel)
        self.update_idletasks()
        h = self.winfo_reqheight()
        scale = self._get_window_scaling()
        x = max(0, round((self.winfo_screenwidth()-width*scale)/2))
        self.geometry(f"{width}x{round(h/scale)}+{x}+84")
        self.note.configure(text="")
        self.deiconify()
        self.lift()
        if critical:
            self.buttons["Proceed"].configure(state="disabled")
        chime()
        start = time.monotonic()
        duration = min(.85, len(question)*.015) if motion_enabled() else 0

        def reveal():
            ratio = min(1,(time.monotonic()-start)/duration) if duration else 1
            self.note.configure(text=question[:max(1,round(len(question)*ratio))])
            if ratio < 1:
                self.after(16,reveal)
            elif critical:
                self.buttons["Proceed"].configure(state="normal")
        reveal()
