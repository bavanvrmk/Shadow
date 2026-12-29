"""Direct, verified controls for Windows default audio and built-in display."""
import re
import time

from .registry import Result, ToolError

_TARGET = (r"(?:(?:my|the|this|your) )?(?:(?:device|system|computer|laptop|screen|display|"
           r"speaker|audio|master|sound|monitor)(?:'s)? )?(volume|sound|brightness)")
_DIRECTION = r"(up|down|increase|raise|reduce|decrease|lower|boost|set|adjust|change)"
_AMOUNT = r"(?: (by |to |at )?(\d{1,3})(?: ?%| percent)?)?"


def _number_words():
    words = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
    numbers = dict(zip(words, range(20)))
    for n, tens in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2):
        numbers[tens] = n*10
        numbers.update({tens+" "+words[i]: n*10+i for i in range(1,10)})
    numbers["one hundred"] = 100
    return numbers


_NUMBERS = _number_words()


def parse(request):
    text = " ".join(request.lower().replace("’", "'").strip(" .!?,").split())
    text = re.sub(r"^(?:(?:hey shadow|shadow|please|can you|could you|would you)[, ]+)+", "", text)
    text = re.sub(r"(?:,? please| for me| a little| a bit)$", "", text)
    # Cohere can return spoken numbers instead of digits.
    amount = re.search(r" ([a-z]+(?:[ -][a-z]+)?)(?= percent$|%$|$)", text)
    if amount:
        for start in (amount.start(1), text.rfind(" ",0,amount.end(1))+1):
            number = _NUMBERS.get(text[start:amount.end(1)].replace("-", " "))
            if number is not None:
                text = text[:start] + str(number) + text[amount.end(1):]
                break
    m = re.fullmatch(r"(?:turn |bring |put )?" + _DIRECTION + " " + _TARGET + _AMOUNT, text)
    if m:
        direction, target, prep, number = m.groups()
    else:
        m = re.fullmatch(r"(?:(?:turn|bring|put) )?" + _TARGET + r" (up|down)" + _AMOUNT, text)
        if m:
            target, direction, prep, number = m.groups()
        else:
            m = re.fullmatch(r"(?:make )?(?:(?:the|my) (?:screen|display|sound|volume) )?(louder|quieter|brighter|dimmer)" + _AMOUNT, text)
            if not m:
                return None
            direction, prep, number = m.groups()
            target = "brightness" if direction in ("brighter","dimmer") else "volume"
    amount = int(number) if number else 10
    if amount > 100:
        return None
    if direction in ("set","adjust","change") or prep in ("to ", "at "):
        if not number or prep == "by ":
            return None
        mode = "set"
    else:
        mode = "lower" if direction in ("lower","reduce","decrease","down","quieter","dimmer") else "raise"
    return dict(device="volume" if target == "sound" else target, mode=mode, amount=amount)


def controls(device):
    if device == "volume":
        import comtypes
        from pycaw.constants import CLSID_MMDeviceEnumerator
        from pycaw.pycaw import IMMDeviceEnumerator, IAudioEndpointVolume, EDataFlow, ERole
        # Ask Core Audio only for the endpoint, without enumerating its properties.
        manager = comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator,
                                            comtypes.CLSCTX_INPROC_SERVER)
        output = manager.GetDefaultAudioEndpoint(EDataFlow.eRender.value, ERole.eMultimedia.value)
        interface = output.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
        endpoint = interface.QueryInterface(IAudioEndpointVolume)
        return (lambda: endpoint.GetMasterVolumeLevelScalar()*100,
                lambda value: endpoint.SetMasterVolumeLevelScalar(value/100, None))
    import win32com.client
    wmi = win32com.client.GetObject("winmgmts:root/wmi")

    def active(name):
        rows = list(wmi.ExecQuery(f"SELECT * FROM {name} WHERE Active=True"))
        if len(rows) != 1:
            raise ToolError("A single adjustable built-in display is required.", "unavailable")
        return rows[0]

    monitor = active("WmiMonitorBrightnessMethods")
    def read():
        panel = active("WmiMonitorBrightness")
        if panel.InstanceName != monitor.InstanceName:
            raise ToolError("The active display changed.", "unavailable")
        return panel.CurrentBrightness
    def write(value):
        params = monitor.Methods_("WmiSetBrightness").InParameters.SpawnInstance_()
        params.Properties_("Timeout").Value = 0
        params.Properties_("Brightness").Value = round(value)
        monitor.ExecMethod_("WmiSetBrightness", params)
    return read, write


def adjust(state, args, stopped):
    if not state.get("guided") or parse(state["objective"]) != args:
        raise ToolError("Device adjustment must match the spoken or typed request.")
    import pythoncom
    pythoncom.CoInitialize()
    read = write = None
    attempted = False
    try:
        device = args["device"]
        read, write = controls(device)
        before = read()
        target = args["amount"]
        if args["mode"] != "set":
            target = max(0, min(100, before + (-target if args["mode"] == "lower" else target)))
        if stopped():
            raise ToolError("Stopped before changing the device.", "unavailable")
        if target != before:
            attempted = True
            write(target)
        deadline = time.monotonic() + .8
        value = read()
        while abs(value - target) > .51 and time.monotonic() < deadline:
            time.sleep(.04)
            value = read()
        if abs(value - target) > .51:
            raise ToolError("Windows did not confirm the new level.", "ambiguous", ambiguous=True)
        summary = f"{device.title()} · {value:.0f}%"
        return Result(summary, evidence=[dict(check=summary, previous=before, current=value)])
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError("Windows could not confirm this device setting.", "unavailable", ambiguous=attempted) from exc
    finally:
        read = write = None
        pythoncom.CoUninitialize()
