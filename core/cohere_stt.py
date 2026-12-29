"""Local Cohere Transcribe 2 Nano via transcribe.cpp 0.6's C API."""
import ctypes as c
import os
from pathlib import Path
import weakref

MODEL = "cohere-transcribe-2.0-nano-Q4_K_M.gguf"


def runtime():
    base = Path(os.environ["LOCALAPPDATA"])
    custom = os.getenv("SHADOW_TRANSCRIBE_DIR")
    roots = [Path(custom)] if custom else [base/"Shadow"/"transcribe", base/"BUADive-Computer"/"voice-0.6"]
    return next((p for p in roots if p.is_absolute() and (p/MODEL).is_file()
                 and (p/"transcribe.dll").is_file()), None)


class Nano:
    def __init__(self, root):
        self.lib = lib = c.CDLL(str(root/"transcribe.dll"))
        ptr, string = c.c_void_p, c.c_char_p
        lib.transcribe_version.restype = string
        if not lib.transcribe_version().lstrip(b"v").startswith(b"0.6."):
            raise RuntimeError("Expected transcribe.cpp 0.6")
        lib.transcribe_init_backends.argtypes = [string]
        lib.transcribe_open.argtypes = [string, ptr, ptr, c.POINTER(ptr)]
        lib.transcribe_close.argtypes = [ptr]
        lib.transcribe_close.restype = None
        lib.transcribe_run.argtypes = [ptr, ptr, c.c_int, ptr]
        lib.transcribe_full_text.argtypes = [ptr]
        lib.transcribe_full_text.restype = string
        self.handle = ptr()
        with os.add_dll_directory(str(root)):
            self.check(lib.transcribe_init_backends(str(root).encode()))
            self.check(lib.transcribe_open(str(root/MODEL).encode(), None, None, c.byref(self.handle)))
        weakref.finalize(self, lib.transcribe_close, self.handle)

    @staticmethod
    def check(code):
        if code:
            raise RuntimeError(f"transcribe.cpp error {code}")

    def decode(self, samples):
        import numpy as np
        pcm = np.ascontiguousarray(samples, dtype=np.float32)
        self.check(self.lib.transcribe_run(self.handle, pcm.ctypes.data, pcm.size, None))
        return (self.lib.transcribe_full_text(self.handle) or b"").decode("utf-8").strip()

# Serialise initialisation so the first mic toggle shares startup warmup.
import threading
_lock = threading.Lock()
_model = None
status = "Standby"


def load(root):
    global _model, status
    with _lock:
        if _model is None:
            status = "Warming up"
            try:
                import numpy as np
                model = Nano(root)
                model.decode(np.zeros(8000, dtype=np.float32))
                _model = model
                status = "Ready"
            except Exception:
                status = "Load failed"
                raise
        return _model


def warm():
    root = runtime()
    if root:
        load(root)
