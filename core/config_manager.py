"""
Configuration Manager for Shadow Automator.
Handles persistent user preferences, vision settings,
mouse speed, and theme configurations in config/settings.json.
"""

import os
import json

CONFIG_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "config"))
CONFIG_FILE = os.path.join(CONFIG_DIR, "settings.json")

VOICE_INPUT_MODES = ("owner", "anyone", "off")
DEFAULT_SETTINGS = {
    "preferred_name": "Boss",
    "voice_input": "owner",
    "voice_device": "",
    "answer_voice": "supertonic",
    "mouse_speed": 0.35,
    "action_delay": 0.3,
    "pii_redaction_enabled": True,
    "visual_thinking_enabled": True,
    "spotlight_theme": "neo_brutalist",
    "spotlight_hotkey": "ctrl+space",
    "auto_refresh_interval": 3000,
}


def load_settings() -> dict:
    """Loads current settings from JSON file, merging with defaults."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    if not os.path.exists(CONFIG_FILE):
        _write_file(DEFAULT_SETTINGS)
        return dict(DEFAULT_SETTINGS)

    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        settings = dict(DEFAULT_SETTINGS)
        settings.update({k: v for k, v in data.items() if k in DEFAULT_SETTINGS})
        if settings["answer_voice"] == "kokoro":
            settings["answer_voice"] = "supertonic"
        if settings["voice_input"] not in VOICE_INPUT_MODES:
            settings["voice_input"] = "owner"
        return settings
    except Exception as exc:
        print(f"[Config] Error loading settings ({exc}), using defaults.")
        return dict(DEFAULT_SETTINGS)


def _write_file(data: dict):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def preferred_name(value):
    if not isinstance(value, str) or len(value) > 32 or any(
            not (ch.isalnum() or ch in " .'-’") for ch in value):
        raise ValueError("Use a name up to 32 characters long.")
    return " ".join(value.split())


def addressed(text):
    name = get_setting("preferred_name")
    if not name or text.casefold().startswith((name.casefold()+",",name.casefold()+"!")):
        return text
    if text.startswith(("Yes, ", "No, ")):
        lead, rest = text.split(", ", 1)
        return f"{lead}, {name}. {rest}"
    if text.startswith(("The ", "Today ", "You ", "Your ", "It's ", "There ", "Here ")):
        text = text[0].lower()+text[1:]
    return f"{name}, {text}"


def save_settings(new_settings: dict) -> dict:
    """Saves updated settings to config/settings.json."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    current = load_settings()
    if "preferred_name" in new_settings:
        new_settings = dict(new_settings, preferred_name=preferred_name(new_settings["preferred_name"]))
    current.update({k: v for k, v in new_settings.items() if k in DEFAULT_SETTINGS})
    _write_file(current)
    return current


def get_setting(key: str, default=None):
    """Retrieves a specific configuration value."""
    settings = load_settings()
    return settings.get(key, default if default is not None else DEFAULT_SETTINGS.get(key))
