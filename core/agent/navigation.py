"""Map explicit launches and Windows known folders to bounded desktop inputs."""
import re

FOLDERS = {"downloads", "documents", "pictures", "music", "desktop", "videos"}
APPS = {"file explorer", "calculator", "notepad", "paint", "spotify", "whatsapp",
        "brave", "google chrome", "microsoft edge", "firefox", "visual studio code",
        "microsoft word", "microsoft excel", "microsoft powerpoint"}
ALIASES = {"brave browser":"brave", "chrome":"google chrome", "edge":"microsoft edge",
           "vs code":"visual studio code", "vscode":"visual studio code",
           "word":"microsoft word", "excel":"microsoft excel", "powerpoint":"microsoft powerpoint"}


def explorer_steps(request):
    from .conversation import requested_app
    parts = re.split(r"\s*(?:,\s*(?:and )?(?:then )?|\s+(?:and then|and|then) )",
                     " ".join(request.casefold().strip(" .!?").split()), maxsplit=5)
    if len(parts) > 1 and parts[0] in ("hello", "please", "hey", "okay"):
        parts.pop(0)
    launch = requested_app(parts[0]) == "file explorer"
    if launch:
        parts.pop(0)
    steps = [{"op":"open" if launch else "focus", "target":"file explorer"}]
    for part in parts:
        match = re.fullmatch(r"(?:please )?(?:click(?: on)?|open|go to|navigate to|select) "
                             r"(?:(?:the|my) )?(\w+)(?: folder)?(?: in file explorer)?(?: please)?", part)
        if not match or match[1] not in FOLDERS:
            return None
        steps.append({"op":"click", "target":match[1].title()})
    return steps if len(steps) > 1 else None


def direct_steps(request, origin):
    from .conversation import requested_app
    steps = explorer_steps(request)
    if steps:
        if steps[0]["op"] == "focus":
            import win32gui
            if not isinstance(origin, int) or not origin or not win32gui.IsWindow(origin) or win32gui.GetClassName(origin) not in ("CabinetWClass","ExploreWClass"):
                return None
        return steps
    app = requested_app(request)
    app = ALIASES.get(app, app)
    if app in APPS:
        return [{"op":"focus" if re.search(r"\b(?:focus|switch to)\b", request, re.I) else "open", "target":app}]
