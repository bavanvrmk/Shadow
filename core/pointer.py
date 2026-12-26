"""Automation-only pointer motion. Leave Windows cursor settings untouched."""
import time

from core.event_bus import EVENT_POINTER_MOTION, event_bus


def move_to(x, y, duration=.16):
    import pyautogui as mouse
    from ui.theme import motion_enabled

    start_x, start_y = mouse.position()
    if not motion_enabled():
        duration = 0
    event_bus.emit(EVENT_POINTER_MOTION, duration)
    start = time.perf_counter()
    while duration:
        t = (time.perf_counter() - start) / duration
        if t >= 1:
            break
        fraction = t*t*(3-2*t)
        mouse.moveTo(round(start_x+(x-start_x)*fraction), round(start_y+(y-start_y)*fraction), _pause=False)
        time.sleep(.008)
    mouse.moveTo(x, y, _pause=False)
