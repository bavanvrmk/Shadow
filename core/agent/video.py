"""Task-scoped Windows Graphics Capture. No frame files or full-screen fallback."""
from collections import deque
import ctypes
import threading
import time

from .registry import ToolError


class WindowVideo:
    def __init__(self, handle, region=None, *, read_text=False):
        self.handle = handle
        self.region = region
        self.read_text = read_text
        self.text_plane = None
        self.control = None
        self.changed = threading.Condition()
        self.closed = False
        self.previous = None
        self.count = 0
        self.events = deque(maxlen=60)
        self.last_motion = 0.
        self.contrast = 0

    def start(self):
        import cv2
        from windows_capture import WindowsCapture
        capture = WindowsCapture(window_hwnd=self.handle, cursor_capture=True, draw_border=False)

        @capture.event
        def on_frame_arrived(frame, control):
            if self.closed:
                return
            try:
                if ctypes.windll.user32.GetForegroundWindow() != self.handle:
                    self.invalidate()
                    return
                pixels = frame.frame_buffer
                if self.region:
                    x, y, w, h = self.region
                    pixels = pixels[y:y+h, x:x+w]
                # The native buffer is valid only in this callback.
                gray = cv2.cvtColor(cv2.resize(pixels, (192,108)), cv2.COLOR_BGRA2GRAY)
                plane = cv2.cvtColor(pixels, cv2.COLOR_BGRA2GRAY) if self.read_text else None
                self.update(gray, plane)
            except Exception:
                self.invalidate()

        @capture.event
        def on_closed():
            self.invalidate()

        self.control = capture.start_free_threaded()

    def update(self, gray, plane=None):
        import cv2
        with self.changed:
            if self.closed:
                return
            now = time.monotonic()
            fraction = 0.
            if self.previous is not None:
                diff = cv2.absdiff(self.previous, gray)
                fraction = cv2.countNonZero(cv2.threshold(diff, 18, 255, cv2.THRESH_BINARY)[1]) / gray.size
                if fraction > .015:
                    self.last_motion = now
            self.previous = gray
            self.text_plane = plane
            self.contrast = int(gray.max()) - int(gray.min())
            self.count += 1
            self.events.append((now, fraction))
            self.changed.notify_all()

    def observe(self, stopped):
        start = time.monotonic()
        with self.changed:
            while True:
                now = time.monotonic()
                if self.closed or stopped():
                    raise ToolError("Window stream stopped or lost focus.", "observe")
                # WGC is change-driven. A static window need not publish duplicates.
                if self.count and self.contrast >= 12 and now-start >= .05:
                    stable = now - self.last_motion >= .10
                    if stable or now-start >= .55:
                        motion = [f for t,f in self.events if now-t <= 1]
                        return dict(frames=self.count, changes=sum(f>0 for f in motion),
                                    peak_change=round(max(motion, default=0.),3), stable=stable)
                if now-start >= 1.5:
                    raise ToolError("No usable video from the target window.", "observe")
                self.changed.wait(.025)

    def visible_text(self):
        """Run local OCR on the latest video buffer only for an explicit screen summary."""
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat
        from winrt.windows.storage.streams import Buffer
        engine = OcrEngine.try_create_from_user_profile_languages()
        with self.changed:
            plane = self.text_plane
        if not engine or plane is None:
            raise ToolError("Install the Windows OCR language pack or retry the window.", "unavailable")
        import cv2
        scale = min(1.6, 3000 / max(plane.shape))
        plane = cv2.resize(plane,None,fx=scale,fy=scale)
        height, width = plane.shape
        buf = Buffer(plane.size)
        buf.length = buf.capacity
        memoryview(buf)[:] = memoryview(plane).cast("B")
        bitmap = SoftwareBitmap.create_copy_from_buffer(buf, BitmapPixelFormat.GRAY8, width, height)
        try:
            import asyncio
            async def recognize():
                return (await engine.recognize_async(bitmap)).text
            return asyncio.run(recognize())
        finally:
            bitmap.close()

    def invalidate(self):
        with self.changed:
            self.closed = True
            self.previous = None
            self.text_plane = None
            self.events.clear()
            self.changed.notify_all()

    def close(self):
        self.invalidate()
        if self.control:
            control, self.control = self.control, None
            try:
                control.stop()
            except RuntimeError:
                # The native session may already have ended with its window.
                # Invalidated callbacks cannot consume further frames.
                pass
