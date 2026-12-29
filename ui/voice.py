"""Voice session integration. All UI changes run on the palette event loop."""
import ctypes
import re
import threading

from core.voice import SPEECH_ACTIVITY, Listener, contact_reply, is_contact_answer, voice_intent


class VoiceControls:
    def _init_voice(self):
        self.listener = Listener(self._ui_events)
        self._setup_panel = None
        self._listening_before_recalibration = None
        self._speech_overlap = None
        self._voice_compact = False
        self._voice_suspended = False
        self._voice_interrupt = None
        self._interrupt_running = False
        self._paused = False
        self._resume_pending = False
        self._voice_note = ""

    def _set_voice_input(self, mode, *, device_changed=False):
        if mode == self.listener.mode and not device_changed:
            return
        # Discard queued speech, wake words and partial setup on a mode change.
        was_listening = self.listener.active and self._listening_before_recalibration is not False
        self.listener.stop()
        self.listener.mode = mode
        self._listening_before_recalibration = None
        self._speech_overlap = None
        self._voice_note = ""
        if self._setup_panel:
            self._voice_setup("")
        if mode == "off":
            self._voice_suspended = False
            if self._voice_compact:
                self.hide_spotlight()
        elif was_listening:
            self.listener.start()
        if getattr(self._task_popup, "voice_reply", False):
            self._task_popup.refresh(False)
        self._paint()

    def _recalibrate_voice(self):
        if self.listener.mode != "owner":
            return "Save Only my voice in Settings before recalibrating."
        if self._listening_before_recalibration is not None or self._setup_panel:
            return "Voice setup is already open. Follow the prompts in Shadow."
        if self.is_processing or self._task_popup or self._voice_suspended or self._paused:
            return "Finish the current task before recalibrating your voice."
        if getattr(self, "_answer_popup", None):
            self._dismiss_answer()
        self._listening_before_recalibration = self.listener.active
        if self.listener.active:
            self.listener.stop()
        self._speech_overlap = None
        self._voice_note = ""
        if self._voice_compact:
            self._morph(self._W, 58)
        self.show_spotlight()
        self.listener.start(recalibrate=True)
        self._paint()
        return ""

    def _voice_setup(self, label):
        from ui.answer import AnswerPanel
        if self._setup_panel:
            self._setup_panel.close()
            self._setup_panel = None
        if label:
            if self._listening_before_recalibration is not None:
                label = label.replace("Voice setup", "Recalibrate voice", 1)
                label += "\nTap this panel to cancel."
            self._setup_panel = AnswerPanel(label, self._toggle_voice, motion=self._motion)
            self._setup_panel.show()
            self.listener.status = "Setting up your voice…"
        else:
            self.listener.status = ""
        self._paint()

    def _toggle_voice(self):
        if self.listener.mode == "off":
            if not self.is_visible:
                self.show_spotlight()
            self._voice_hint("Voice input off · enable in Settings")
            return
        if self._voice_suspended:
            self._voice_suspended = False
            return
        if self.listener.active:
            self.listener.stop()
            self._listening_before_recalibration = None
            if self._setup_panel:
                self._voice_setup("")
            self._speech_overlap = None
            if self._voice_compact:
                self.hide_spotlight()
        else:
            if not self.is_visible:
                self.show_spotlight()
            self.listener.start()
        self._voice_note = ""
        if getattr(self._task_popup,"voice_reply",False):
            self._task_popup.refresh(self.listener.ready)
        self._paint()

    def _voice_hint(self, text):
        self._voice_note = text
        self._paint()
        if self.is_processing:
            self._expand(True)
        def clear():
            if self._voice_note == text:
                self._voice_note = ""
                self._paint()
        self.after(2600,clear)

    def _voice_label(self):
        if self.listener.status:
            return self.listener.status
        if self._voice_note:
            return self._voice_note
        if self._paused:
            return "Paused · say “Shadow, resume”"
        if self.listener.ready and self.listener.mode == "anyone":
            return "Listening · any voice can reply" if self.listener.reply_window is not None else "Listening · any voice can say “Shadow”"
        if self.listener.ready and self.listener.reply_window is not None:
            if getattr(self, "_answer_popup", None) and self._playback.paused.is_set():
                return "Paused · say continue or ask a question"
            return "Listening · reply anytime"
        if self.listener.ready:
            return "Listening · say “Shadow, …”"
        if self.listener.active:
            return "Starting microphone…"
        return ""

    def _voice_event(self, kind, data):
        if kind == "voice_input":
            self._set_voice_input(data)
        elif kind == "voice_recalibrate":
            if data.set_running_or_notify_cancel():
                data.set_result(self._recalibrate_voice())
        elif kind == "voice_toggle":
            self._toggle_voice()
        elif kind == "voice_setup" and data[0] == self.listener.session:
            self._voice_setup(data[1])
            if not data[1]:
                previous = self._listening_before_recalibration
                self._listening_before_recalibration = None
                if previous is False:
                    self.listener.stop()
                self._voice_hint("Voice enrolled · ready" if previous is None else "Voice recalibrated")
        elif kind == "voice_ready" and data == self.listener.session:
            self.listener.ready = True
            self.listener.status = ""
            if getattr(self._task_popup,"voice_reply",False):
                self._task_popup.refresh(True)
            self._paint()
        elif kind == "voice_hint" and data[0] == self.listener.session:
            self.listener.status = ""
            self._speech_overlap = None
            # An unverified speaker must never expand the HUD, pause playback,
            # change tasks or trigger a spoken response.
            if not self.is_processing and not self._task_popup and not getattr(self, "_answer_popup", None):
                self._voice_hint(data[1])
            else:
                self._paint()
        elif kind == "voice_status" and data[0] == self.listener.session:
            self.listener.status = data[1]
            if data[1] in SPEECH_ACTIVITY:
                self._voice_note = ""
            # Remember overlap until the decoded transcript arrives, even
            # if playback finishes during recognition. Never pause on VAD.
            if not data[1]:
                self._speech_overlap = None
            elif data[1] in SPEECH_ACTIVITY and getattr(self, "_answer_popup", None):
                if not self._playback.finished.is_set() and not self._playback.paused.is_set():
                    self._speech_overlap = self._playback
            self._paint()
        elif kind == "voice_closed" and data == self.listener.session:
            loading = not self.listener.ready and self.listener.status != "Opening microphone…"
            self.listener.stop()
            self._listening_before_recalibration = None
            if self._setup_panel:
                self._voice_setup("")
            self._speech_overlap = None
            if getattr(self._task_popup,"voice_reply",False):
                self._task_popup.refresh(False)
            self._voice_hint("Check speech model installation" if loading else "Check microphone access")
        elif kind == "speech":
            session, text = data
            if session != self.listener.session or not self.listener.ready:
                return
            implicit = isinstance(text, tuple)
            if implicit:
                window, text = text
                if window is not self.listener.reply_window:
                    return
            if text.strip():
                self._heard(text, implicit=implicit)
        elif kind == "voice_settled":
            self._settled(*data)
        elif kind == "voice_bound":
            self._interrupt_when_bound()

    def _follow_up(self, text):
        if getattr(self, "_answer_id", None) and re.match(
                r"^(?:(?:why|how|what else|tell me more|go on|give me an example|say more)[?.! ]*$|"
                r"(?:and |but )?(?:what|how) about\b|and\b|tomorrow\b|"
                r"(?:what|where|when|which|why|who|is|does|can|could|tell|explain)\b.*"
                r"\b(?:that|it|those|they|there|them|again|first|second|last|tomorrow|next)\b)",
                text.strip(), re.I):
            return self._answer_id

    def _answer_echo(self, text):
        """Catch residual playback including Windows speech without a PCM reference."""
        from core.speaker import spoken_text
        def words(value):
            return " ".join(re.findall(r"\w+", spoken_text(value).casefold()))
        phrase = words(text)
        if not phrase:
            return True
        return (" "+phrase+" ") in (" "+words(self._answer_text)+" ")

    def _directed_reply(self, text):
        """During playback, require a question, a correction or a clear follow-up."""
        return bool(re.match(
            r"^(?:(?:and |but )?(?:today|tomorrow|yesterday|monday|tuesday|wednesday|thursday|friday|saturday|sunday)[.?! ]*$|"
            r"(?:(?:please|and|but)[ ,]+)?(?:what|when|where|which|why|who|whose|how|"
            r"can you|could you|would you|do I|do we|is (?:it|that|there)|"
            r"are (?:there|you|they)|tell me|explain|clarify|summari[sz]e|"
            r"skip|go back|I meant|I mean|no[ ,]+I said|actually)\b[\s,]+\w)",
            text.strip(), re.I))

    def _answer_control(self, text):
        command = re.sub(r"^(?:hey[ ,]+)?shadow[ ,]+|[.!?,]+$", "", text.strip().casefold()).strip()
        command = re.sub(r"^(?:please |can you |could you )| please$", "", command)
        if command in ("pause", "pause reading", "hold on", "pause speech"):
            self._pause_answer(True)
        elif command in ("resume", "continue", "keep reading", "resume reading"):
            self._pause_answer(False)
        elif re.fullmatch(r"(?:repeat(?: that| it)?|say (?:that|it) again|read (?:it|that) again|again)", command):
            self._replay_answer()
        elif re.fullmatch(r"(?:(?:repeat|say|read|speak|talk)(?: it| that)? )?(?:a (?:little|bit) )?(?:slower|faster|more slowly)", command):
            self._replay_answer(.12 if command.endswith("faster") else -.12)
        elif command in ("stop talking", "stop reading", "quiet", "that's enough", "that’s enough"):
            self._dismiss_answer()
        else:
            return False
        return True

    def _heard(self, text, *, implicit=False):
        from core.agent.conversation import route, local_reply, requested_app
        from core.agent.window_layout import requested as layout_requested
        if voice_intent(text)[0] == "mute":
            if self.listener.active:
                self._toggle_voice()
                from core.voice import mute_chime
                mute_chime()
            return
        from core.agent.device import parse as device_request
        from core.agent.navigation import explorer_steps
        navigation = explorer_steps(text)
        if implicit and getattr(self, "_folder_reply", None) is not None and self.listener.reply_window is self._folder_reply:
            if navigation and navigation[0]["op"] == "focus" and not self.is_processing:
                self.listener.reply_window = None
                if ctypes.windll.user32.IsWindow(self._folder_handle):
                    self._origin = self._folder_handle
                else:
                    # Windows can retire a transient Explorer handle after launch.
                    # Reacquire Explorer explicitly, never click in the new foreground.
                    text = "Open File Explorer and " + text
                self._run_voice(text)
            return
        mic_check = route(text) == "mic"
        if mic_check and (self.is_processing or self._task_popup or self._paused or self._voice_interrupt):
            # An aside must not replace a running task or answer its clarification.
            from core import speaker
            from core.config_manager import addressed
            reply = addressed(local_reply(text, True))
            self._voice_hint(reply)
            speaker.say(reply)
            return
        if getattr(self, "_answer_popup", None):
            if self._answer_control(text):
                return
            intent, _ = voice_intent(text)
            if intent == "cancel":
                self._dismiss_answer()
                return
            if implicit and (self._speech_overlap is self._playback or (
                    not self._playback.finished.is_set() and not self._playback.paused.is_set())):
                if self._answer_echo(text) or not (mic_check or requested_app(text) or device_request(text) or navigation or layout_requested(text)
                                                   or self._directed_reply(text)):
                    return
            if self._answer_id and (implicit or self._follow_up(text)):
                if re.fullmatch(r"(?:okay|ok|thanks|thank you|got it)[.! ]*",text,re.I):
                    self._dismiss_answer()
                    return
                self._execute_command_text(text.strip(), voice=True, reply_to=self._answer_id)
                return
            if implicit:
                return
            self._dismiss_answer()
        prompt = getattr(self._task_popup, "contact", None)
        answering = (getattr(self._task_popup,"voice_reply",False) and not self.is_processing
                     and not self._voice_interrupt)
        if answering and (voice_intent(text)[0] == "cancel" or re.fullmatch(
                r"(?:please )?(?:never ?mind|dismiss|cancel it|stop now)[.!? ]*", text, re.I)):
            self._respond_to_task(self._agent_task_id, "cancel", {})
            return
        if answering and not prompt:
            intent, _ = voice_intent(text)
            if intent not in ("cancel","mute","pause","replace","unmatched"):
                self._respond_to_task(self._agent_task_id, "resume", {"feedback":text.strip()})
                return
        if text.strip(" .!?").isdigit() and (not prompt or self.is_processing):
            return
        if prompt and not self.is_processing and not self._voice_interrupt:
            intent, _ = voice_intent(text)
            if implicit and text.casefold().strip(" .!?") in ("yes","yeah","correct","that one"):
                return
            if intent == "run" and is_contact_answer(text):
                name = contact_reply(text,prompt["choices"])
                if not name or name.casefold() == prompt["query"].casefold():
                    self._task_popup.note.configure(text="Say a different name or number\n"+self._task_popup.suggestions)
                    return
                self._respond_to_task(self._agent_task_id, "resume", {"feedback":text})
                return
        if implicit and voice_intent(text)[0] not in ("cancel","mute"):
            return
        busy = self.is_processing or self._task_popup or self._paused or self._voice_interrupt
        current = getattr(self,"_requested_command",None) if busy else None
        if self._voice_interrupt and self._voice_interrupt[0] in ("steer","replace"):
            current = self._voice_interrupt[1]
        action, value = voice_intent(text,current)
        if action == "run":
            self._run_voice(value)
        elif action == "unmatched":
            self._voice_hint("No matching active instruction")
        elif action == "resume":
            if self._voice_interrupt:
                self._resume_pending = True
            elif self._paused:
                self._resume_voice()
        elif action in ("cancel","pause","replace","steer"):
            if not current:
                self._paint()
                return
            if action == "pause" and (self._paused or self._task_popup):
                return
            if self._voice_interrupt and self._voice_interrupt[0] == "cancel":
                return
            self._resume_pending = False
            self._voice_interrupt = (action,value)
            self._voice_hint({"pause":"Pausing…","cancel":"Stopping…"}.get(action,"Updating…"))
            self._interrupt_when_bound()

    def _interrupt_when_bound(self):
        if not self._voice_interrupt or self._interrupt_running or not self._agent_task_id:
            return
        task_id = self._agent_task_id
        operation = "cancel" if self._voice_interrupt[0]=="cancel" else "pause"
        self._interrupt_running = True
        def interrupt():
            from core.agent.service import get_service
            try:
                state = get_service().interrupt(task_id,operation)
            except Exception:
                state = {}
            self._ui_events.put(("voice_settled",(task_id,state)))
        threading.Thread(target=interrupt,daemon=True).start()

    def _settled(self, task_id, state):
        if not self._voice_interrupt or task_id != self._agent_task_id:
            return
        self._interrupt_running = False
        action, replacement = self._voice_interrupt
        if action == "cancel" and state.get("status")=="paused":
            self._interrupt_when_bound()
            return
        self._voice_interrupt = None
        resume, self._resume_pending = self._resume_pending, False
        self._voice_note = ""
        if not state:
            self._voice_hint("Check the current task")
            return
        self._close_task_popup()
        self.is_processing = False
        self._paused = state["status"]=="paused"
        if action in ("steer","replace") and self._paused:
            from core.agent.service import get_service
            try:
                get_service().steer(task_id,replacement)
            except (ValueError,KeyError):
                self._step = "Paused · check the last action"
                self._morph(380,56)
                return
            self._requested_command = replacement
            self._paused = False
            self.is_processing = True
            self._step = "Updating…"
            self._progress = 0
            self._paint()
            self._tick_timer()
            return
        if self._paused:
            self._step = "Paused"
            self._morph(380,56)
            if resume:
                self._resume_voice()
            return
        if state["status"]=="uncertain":
            self._show_notice("Check the last action before continuing",4000)
        elif action in ("steer","replace"):
            self._show_notice("Task already ended · update not applied",2400)
        else:
            self._show_notice("Stopped" if state["status"]=="cancelled" else "Task finished",1200)

    def _resume_voice(self):
        from core.agent.service import get_service
        self._paused = False
        self.is_processing = True
        try:
            get_service().command(self._agent_task_id,"resume")
        except (ValueError,KeyError):
            self._paused = True
            self.is_processing = False
            self._voice_hint("Unable to resume")
            return
        self._tick_timer()

    def _run_voice(self, command):
        self._voice_compact = False
        if hasattr(ctypes, "windll"):
            user = ctypes.windll.user32
            handle = user.GetForegroundWindow()
            if handle and handle != user.GetAncestor(self.winfo_id(),2):
                self._origin = handle
        self._voice_note = ""
        self._execute_command_text(command,voice=True)
