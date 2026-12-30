"""Single-use Antigravity workers. Only static instructions can be preloaded."""
import atexit
import json
import os
import queue
import subprocess
import threading
import time
from tempfile import TemporaryDirectory

from core.llm_client import _executable
from .registry import ToolError


def _spawn(directory, model):
    denied = [f"{tool}(*)" for tool in ("command", "read_file", "write_file", "read_url", "execute_url", "mcp")]
    args = [_executable(), "--disable-slash-commands",
            "--settings", json.dumps({"permissions": {"deny": denied}}),
            "--input-format", "stream-json", "--output-format", "stream-json"]
    if not model or model.endswith("-low"):
        args.extend(["--effort", "low"])
    if model:
        args.extend(["--model", model])
    env = {k:v for k,v in os.environ.items() if k not in ("GOOGLE_API_KEY", "GEMINI_API_KEY")}
    return subprocess.Popen([*args, "--print", ""], cwd=directory, env=env,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class Standby:
    """One idle CLI process, never the conversation from a previous task."""
    def __init__(self, model=None, *, preload=False):
        self.model = model or os.getenv("ANTIGRAVITY_MODEL", "").strip() or "gemini-helium-low"
        self.lock = threading.RLock()
        self.worker = None
        self.folder = None
        self.preload = preload
        self.preparing = None
        self.ready = None
        self.closed = False

    def _start(self):
        return _spawn(self.folder.name, self.model)

    def warm(self):
        with self.lock:
            if self.closed:
                return
            if not self.folder:
                self.folder = TemporaryDirectory(prefix="shadow-plan-", ignore_cleanup_errors=True)
            try:
                if not self.worker or self.worker.poll() is not None:
                    self.worker = self._start()
                if self.preload and not self.preparing and (not self.ready or self.ready.poll() is not None):
                    self.preparing = self._start()
                    threading.Thread(target=self._prepare, args=(self.preparing,), daemon=True).start()
            except (OSError, RuntimeError):
                return

    def _prepare(self, process):
        from .desktop_plan import INSTRUCTIONS
        # The warm-up has no task, screen, history or command. Never send a
        # second user's request to a conversation that saw a real task.
        try:
            raw = _response(process, INSTRUCTIONS+"\nNo request yet. Reply READY only.", preload=True)
        except ToolError:
            raw = ""
        with self.lock:
            self.preparing = None
            if not self.closed and raw == "READY" and process.poll() is None:
                self.ready = process
                return
        if process.poll() is None:
            process.terminate()

    def close(self):
        with self.lock:
            self.closed = True
            for process in (self.worker, self.preparing, self.ready):
                if process and process.poll() is None:
                    process.terminate()
                    process.wait(timeout=3)
            self.worker = None
            if self.folder:
                self.folder.cleanup()
                self.folder = None

    def __call__(self, prompt, register=None, *, stopped=None):
        with self.lock:
            from .desktop_plan import INSTRUCTIONS
            prepared = self.ready and self.ready.poll() is None and prompt.startswith(INSTRUCTIONS+"\n")
            if prepared:
                process, self.ready = self.ready, None
                prompt = prompt[len(INSTRUCTIONS)+1:]
            else:
                process, self.worker = self.worker, None
        if process is None or process.poll() is not None:
            self.warm()
            with self.lock:
                process, self.worker = self.worker, None
        if not process:
            raise ToolError("Antigravity CLI unavailable. Check agy login and ANTIGRAVITY_CLI.", "unavailable")
        if register:
            register(process)
        if not prepared:
            threading.Thread(target=self.warm, daemon=True).start()
        try:
            return _response(process, prompt, stopped=stopped)
        finally:
            # Keep the static setup turn off the critical path of a live request.
            if prepared:
                threading.Thread(target=self.warm, daemon=True).start()


video_reviewer = Standby(os.getenv("ANTIGRAVITY_MODEL", "").strip() or "gemini-4-hydrogen-low")
atexit.register(video_reviewer.close)


def _response(process, prompt, *, stopped=None, preload=False):
    # The CLI can spend seconds exiting after it publishes a final answer.
    # Use only the terminal result, never a partial step_update.
    expired = threading.Event()

    def timeout():
        expired.set()
        process.kill()

    timer = threading.Timer(38, timeout)
    timer.daemon = True
    timer.start()
    finished = threading.Event()
    if stopped:
        def cancel_review():
            while not finished.wait(.1):
                if stopped():
                    process.kill()
                    return
        threading.Thread(target=cancel_review,daemon=True).start()
    try:
        process.stdin.write(json.dumps({"event":"user","message":{"content":prompt}}) + "\n")
        process.stdin.flush()
        if not preload:
            process.stdin.close()
        for line in process.stdout:
            if not line.strip():
                continue
            event = json.loads(line)
            if event.get("event") == "result":
                result = event["result"]
                if not expired.is_set() and result.get("status") == "SUCCESS":
                    return result["response"].strip()
                break
    except (OSError, KeyError, ValueError, AttributeError, TypeError):
        pass
    finally:
        finished.set()
        timer.cancel()
        if not preload:
            threading.Thread(target=_reap, args=(process,), daemon=True).start()
    if expired.is_set():
        raise ToolError("Antigravity timed out. No new inputs were issued.", "unavailable")
    raise ToolError("Antigravity did not return a plan. Check CLI sign-in, connection and quota.", "unavailable")


def _reap(process):
    process.stdout.close()
    try:
        process.wait(timeout=4)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


class FastPlanner:
    """Only the winning JSON reaches the executor. Neither CLI may operate the desktop."""
    def __init__(self):
        override = os.getenv("ANTIGRAVITY_MODEL", "").strip()
        self.primary = Standby(override or "gemini-helium-low",
                               preload=os.getenv("SHADOW_PRELOAD_PLANNER","1") == "1")
        self.backup = None if override else Standby("gemini-4-hydrogen-low")
        self.delay = .65

    def warm(self):
        self.primary.warm()
        if self.backup:
            self.backup.warm()

    def close(self):
        self.primary.close()
        if self.backup:
            self.backup.close()

    def __call__(self, prompt, *, stopped=lambda:False, progress=lambda _:None, validate=None):
        replies = queue.Queue()
        finished = threading.Event()
        lock = threading.Lock()
        active = {}

        def register(process):
            with lock:
                if finished.is_set():
                    process.terminate()
                else:
                    active[threading.get_ident()] = process

        def ask(worker):
            try:
                raw = worker(prompt, register)
                data = json.loads(raw.strip().removeprefix("```json").removesuffix("```"))
                if not isinstance(data, dict) or not (data.get("steps") or data.get("question")):
                    raise ValueError()
                if validate:
                    validate(raw)
                result = raw
            except Exception as exc:
                result = exc
            finally:
                with lock:
                    active.pop(threading.get_ident(), None)
            replies.put(result)

        def launch(worker):
            threading.Thread(target=ask, args=(worker,), daemon=True).start()

        def receive(seconds):
            deadline = time.monotonic() + seconds
            while not stopped():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                try:
                    return replies.get(timeout=min(.2,remaining))
                except queue.Empty:
                    continue
            raise ToolError("Planning stopped.", "unavailable")

        prepared = isinstance(self.primary, Standby) and self.primary.ready is not None
        launch(self.primary)
        try:
            delay = 1.0 if prepared else self.delay
            first = receive(delay if self.backup else 39)
            if isinstance(first, str):
                return first
            answer = first
            if self.backup:
                progress("Trying Hydrogen Low…")
                launch(self.backup)
                for _ in range(2 if first is None else 1):
                    answer = receive(39)
                    if isinstance(answer, str):
                        return answer
                    if answer is None:
                        break
            if isinstance(answer, ToolError):
                raise answer
            if answer is None:
                raise ToolError("Antigravity timed out.", "unavailable")
            raise ToolError("Return only a JSON object containing steps or a question.")
        finally:
            with lock:
                finished.set()
                for process in active.values():
                    if process.poll() is None:
                        process.terminate()


standby = FastPlanner()
atexit.register(standby.close)
